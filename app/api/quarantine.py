"""Dead-letter quarantine inspection and RBAC-protected replay routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.ingest import (
    IdempotencyConflictError,
    format_validation_error,
    parse_json_body,
    persist_audit_event,
)
from app.db import get_db
from app.logging_config import logger
from app.models import QuarantinedEvent, utc_now
from app.schemas import (
    AuditEvent,
    BulkHealRequest,
    BulkHealResponse,
    QuarantineListResponse,
    ReplayResponse,
    serialize_processed,
    serialize_quarantined,
)
from app.security import OperatorContext, record_audit_log, require_roles

router = APIRouter(tags=["quarantine"])


@router.get("/quarantine", response_model=QuarantineListResponse)
def list_quarantined_events(
    status: Literal["quarantined", "replayed"] | None = Query(
        default=None,
        description="Optional filter by quarantine lifecycle status.",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> QuarantineListResponse:
    """Return paginated tenant-scoped dead-letter records for inspection and replay."""
    base_stmt = select(QuarantinedEvent).where(QuarantinedEvent.tenant_id == context.tenant_id)
    count_stmt = select(func.count(QuarantinedEvent.id)).where(
        QuarantinedEvent.tenant_id == context.tenant_id
    )

    if status is not None:
        base_stmt = base_stmt.where(QuarantinedEvent.status == status)
        count_stmt = count_stmt.where(QuarantinedEvent.status == status)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        base_stmt.order_by(QuarantinedEvent.created_at.desc(), QuarantinedEvent.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return QuarantineListResponse(
        items=[serialize_quarantined(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/quarantine/{quarantine_id}/replay", response_model=ReplayResponse)
async def replay_quarantined_event(
    quarantine_id: int,
    request: Request,
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> ReplayResponse:
    """Validate a patched payload for a quarantined event, commit, and write AuditLog."""
    quarantined = db.scalar(
        select(QuarantinedEvent).where(
            QuarantinedEvent.id == quarantine_id,
            QuarantinedEvent.tenant_id == context.tenant_id,
        )
    )
    if quarantined is None:
        raise HTTPException(status_code=404, detail=f"Quarantined event {quarantine_id} not found")
    if quarantined.status == "replayed":
        raise HTTPException(
            status_code=409,
            detail=f"Quarantined event {quarantine_id} has already been replayed",
        )

    patched_body = await parse_json_body(request)
    try:
        event = AuditEvent.model_validate(patched_body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=format_validation_error(exc)) from exc

    ingest_status, processed_row = persist_audit_event(
        db,
        event,
        tenant_id=context.tenant_id,
        auto_commit=False,
    )
    quarantined.status = "replayed"
    quarantined.replayed_at = utc_now()
    record_audit_log(
        db=db,
        context=context,
        action="quarantine_replay",
        resource_type="quarantined_events",
        resource_id=quarantined.id,
        details={
            "idempotency_key": processed_row.idempotency_key,
            "ingest_status": ingest_status,
        },
    )
    db.commit()
    db.refresh(quarantined)
    db.refresh(processed_row)

    logger.info(
        "Quarantined event replayed",
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "quarantine_id": quarantined.id,
                "idempotency_key": processed_row.idempotency_key,
                "ingest_status": ingest_status,
                "status": "replayed",
            }
        },
    )
    return ReplayResponse(
        status="replayed",
        quarantine_id=quarantined.id,
        ingest_status=ingest_status,
        record=serialize_processed(processed_row),
    )


def _apply_heal_rules(
    raw_payload: dict[str, Any],
    field_renames: dict[str, str],
    default_values: dict[str, Any],
) -> dict[str, Any]:
    """Return a copy of raw_payload with field renames and fallback defaults applied."""
    patched: dict[str, Any] = dict(raw_payload)
    for old_key, new_key in field_renames.items():
        if old_key in patched:
            moved_value = patched.pop(old_key)
            existing = patched.get(new_key)
            if existing is None or existing == "":
                patched[new_key] = moved_value

    for key, default_val in default_values.items():
        existing = patched.get(key)
        if key not in patched or existing is None or existing == "":
            patched[key] = default_val
    return patched


@router.post("/quarantine/bulk-heal", response_model=BulkHealResponse)
def bulk_heal_quarantined_events(
    payload: BulkHealRequest,
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> BulkHealResponse:
    """Apply deterministic field renames and defaults across open tenant quarantine rows."""
    rows = db.scalars(
        select(QuarantinedEvent)
        .where(
            QuarantinedEvent.tenant_id == context.tenant_id,
            QuarantinedEvent.status == "quarantined",
        )
        .order_by(QuarantinedEvent.id.desc())
        .limit(payload.limit)
    ).all()

    replayed = 0
    still_quarantined = 0

    for row in rows:
        if not isinstance(row.raw_payload, dict):
            still_quarantined += 1
            continue

        patched = _apply_heal_rules(
            row.raw_payload,
            payload.field_renames,
            payload.default_values,
        )
        try:
            event = AuditEvent.model_validate(patched)
        except ValidationError as exc:
            row.error_reason = format_validation_error(exc)
            still_quarantined += 1
            continue

        try:
            with db.begin_nested():
                persist_audit_event(
                    db,
                    event,
                    tenant_id=context.tenant_id,
                    auto_commit=False,
                )
        except (IdempotencyConflictError, HTTPException) as exc:
            row.error_reason = str(getattr(exc, "detail", exc))
            still_quarantined += 1
            continue

        row.status = "replayed"
        row.replayed_at = utc_now()
        replayed += 1

    record_audit_log(
        db=db,
        context=context,
        action="quarantine_bulk_heal",
        resource_type="quarantined_events",
        resource_id="bulk",
        details={
            "matched": len(rows),
            "replayed": replayed,
            "still_quarantined": still_quarantined,
            "field_renames": payload.field_renames,
            "default_values": list(payload.default_values.keys()),
        },
    )
    db.commit()

    logger.info(
        "Bulk quarantine auto-heal completed",
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "matched": len(rows),
                "replayed": replayed,
                "still_quarantined": still_quarantined,
            }
        },
    )
    return BulkHealResponse(
        matched=len(rows),
        replayed=replayed,
        still_quarantined=still_quarantined,
    )
