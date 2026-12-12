"""Dead-letter quarantine inspection and RBAC-protected replay routes."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.ingest import format_validation_error, parse_json_body, persist_audit_event
from app.db import get_db
from app.logging_config import logger
from app.models import QuarantinedEvent, utc_now
from app.schemas import (
    AuditEvent,
    QuarantineListResponse,
    ReplayResponse,
    serialize_processed,
    serialize_quarantined,
)
from app.security import OperatorContext, get_operator_context, record_audit_log, require_roles

router = APIRouter(tags=["quarantine"])


@router.get("/quarantine", response_model=QuarantineListResponse)
def list_quarantined_events(
    status: Literal["quarantined", "replayed"] | None = Query(
        default=None,
        description="Optional filter by quarantine lifecycle status.",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(get_operator_context),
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

    ingest_status, processed_row = persist_audit_event(db, event, tenant_id=context.tenant_id)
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
