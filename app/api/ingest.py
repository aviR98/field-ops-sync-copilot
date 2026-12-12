"""Idempotent ingestion, event listing, and PII-redacted tenant export routes."""

import csv
import hashlib
import io
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.logging_config import logger
from app.models import ProcessedEvent, QuarantinedEvent, utc_now
from app.schemas import (
    AuditEvent,
    BatchIngestSummary,
    EventsListResponse,
    ExportEventsResponse,
    IngestResponse,
    ProcessedEventRecord,
    QuarantineAcceptedResponse,
    serialize_processed,
)
from app.security import OperatorContext, get_operator_context, record_audit_log, require_roles
from app.services.hybrid_search import compute_event_embedding
from app.services.pii_redactor import redact_pii

router = APIRouter(tags=["ingestion"])


class IdempotencyConflictError(Exception):
    """Raised when an existing idempotency_key is reused with a different payload_hash."""

    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__(f"idempotency_key '{idempotency_key}' reused with a different payload")


def compute_payload_hash(event: AuditEvent) -> str:
    """Compute canonical SHA-256 hex digest over normalized AuditEvent content fields."""
    canonical = json.dumps(
        {
            "device_id": event.device_id,
            "site_code": event.site_code,
            "raw_notes": event.raw_notes,
            "payload": event.payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def format_validation_error(exc: ValidationError) -> str:
    """Format Pydantic validation errors into a concise human-readable reason."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "body"
        parts.append(f"{loc}: {err.get('msg', 'validation failed')}")
    return "; ".join(parts)


def extract_source_hint(raw_body: Any) -> str | None:
    """Extract a best-effort source identifier from unvalidated JSON payloads."""
    if not isinstance(raw_body, dict):
        return None
    for key in ("site_code", "device_id", "idempotency_key"):
        val = raw_body.get(key)
        if isinstance(val, str) and val.strip():
            return f"{key}={val.strip()[:200]}"
    return None


async def parse_json_body(request: Request) -> Any:
    """Parse raw request JSON or raise HTTP 422 on malformed syntax."""
    try:
        return await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid JSON payload: {exc}") from exc


def persist_audit_event(
    db: Session,
    event: AuditEvent,
    tenant_id: str,
) -> tuple[Literal["ingested", "duplicate_ignored"], ProcessedEvent]:
    """Insert a new ProcessedEvent or return existing row on matching payload_hash."""
    new_hash = compute_payload_hash(event)
    existing = db.scalar(
        select(ProcessedEvent).where(ProcessedEvent.idempotency_key == event.idempotency_key)
    )
    if existing is not None:
        if existing.tenant_id != tenant_id:
            raise HTTPException(
                status_code=409,
                detail="idempotency_key already claimed under another tenant",
            )
        if existing.payload_hash is not None and existing.payload_hash != new_hash:
            raise IdempotencyConflictError(event.idempotency_key)
        return "duplicate_ignored", existing

    record = ProcessedEvent(
        tenant_id=tenant_id,
        idempotency_key=event.idempotency_key,
        device_id=event.device_id,
        site_code=event.site_code,
        raw_notes=event.raw_notes,
        payload=event.payload,
        payload_hash=new_hash,
        embedding=compute_event_embedding(
            site_code=event.site_code,
            device_id=event.device_id,
            raw_notes=event.raw_notes,
            payload=event.payload,
        ),
        ingested_at=utc_now(),
    )
    db.add(record)
    try:
        db.commit()
        db.refresh(record)
        return "ingested", record
    except IntegrityError as exc:
        db.rollback()
        concurrent = db.scalar(
            select(ProcessedEvent).where(ProcessedEvent.idempotency_key == event.idempotency_key)
        )
        if concurrent is None:
            raise
        if concurrent.tenant_id != tenant_id:
            raise HTTPException(
                status_code=409,
                detail="idempotency_key already claimed under another tenant",
            ) from exc
        if concurrent.payload_hash is not None and concurrent.payload_hash != new_hash:
            raise IdempotencyConflictError(event.idempotency_key) from exc
        return "duplicate_ignored", concurrent


@router.post(
    "/ingest",
    response_model=IngestResponse,
    responses={202: {"model": QuarantineAcceptedResponse}},
)
async def ingest_audit_event(
    request: Request,
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> IngestResponse | JSONResponse:
    """Ingest valid audit events once per tenant and quarantine schema-drifted payloads."""
    raw_body = await parse_json_body(request)

    try:
        event = AuditEvent.model_validate(raw_body)
    except ValidationError as exc:
        error_reason = format_validation_error(exc)
        quarantined = QuarantinedEvent(
            tenant_id=context.tenant_id,
            raw_payload=raw_body,
            error_reason=error_reason,
            source_hint=extract_source_hint(raw_body),
            status="quarantined",
            created_at=utc_now(),
        )
        db.add(quarantined)
        db.commit()
        db.refresh(quarantined)
        logger.warning(
            "Schema-drifted audit event quarantined",
            extra={
                "event_data": {
                    "tenant_id": context.tenant_id,
                    "quarantine_id": quarantined.id,
                    "source_hint": quarantined.source_hint,
                    "status": "quarantined",
                }
            },
        )
        body = QuarantineAcceptedResponse(
            status="quarantined",
            quarantine_id=quarantined.id,
            error_reason=error_reason,
        )
        return JSONResponse(status_code=202, content=body.model_dump())

    status, row = persist_audit_event(db, event, tenant_id=context.tenant_id)
    serialized = serialize_processed(row)
    log_message = (
        "Duplicate audit event ignored" if status == "duplicate_ignored" else "Audit event ingested"
    )
    logger.info(
        log_message,
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "idempotency_key": event.idempotency_key,
                "site_code": event.site_code,
                "device_id": event.device_id,
                "status": status,
            }
        },
    )
    return IngestResponse(
        status=status,
        idempotency_key=row.idempotency_key,
        received_at=serialized.ingested_at,
        record=serialized,
    )


@router.get("/events", response_model=EventsListResponse)
def list_processed_events(
    site_code: str | None = Query(default=None, description="Optional site_code filter."),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> EventsListResponse:
    """Return paginated tenant-scoped processed events ordered from newest to oldest."""
    base_stmt = select(ProcessedEvent).where(ProcessedEvent.tenant_id == context.tenant_id)
    count_stmt = select(func.count(ProcessedEvent.id)).where(
        ProcessedEvent.tenant_id == context.tenant_id
    )

    if site_code is not None:
        base_stmt = base_stmt.where(ProcessedEvent.site_code == site_code)
        count_stmt = count_stmt.where(ProcessedEvent.site_code == site_code)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        base_stmt.order_by(ProcessedEvent.ingested_at.desc(), ProcessedEvent.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return EventsListResponse(
        items=[serialize_processed(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/events/export", response_model=ExportEventsResponse)
def export_tenant_events(
    limit: int = Query(default=100, ge=1, le=1000),
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> ExportEventsResponse:
    """Export PII-redacted events for the caller's tenant and record an RBAC audit log."""
    rows = db.scalars(
        select(ProcessedEvent)
        .where(ProcessedEvent.tenant_id == context.tenant_id)
        .order_by(ProcessedEvent.id.asc())
        .limit(limit)
    ).all()

    exported_items: list[ProcessedEventRecord] = []
    for row in rows:
        serialized = serialize_processed(row)
        serialized.raw_notes = redact_pii(serialized.raw_notes).redacted_text
        exported_items.append(serialized)

    record_audit_log(
        db=db,
        context=context,
        action="data_export",
        resource_type="processed_events",
        resource_id=context.tenant_id,
        details={"exported_count": len(exported_items), "limit": limit},
    )
    db.commit()

    return ExportEventsResponse(
        tenant_id=context.tenant_id,
        exported_count=len(exported_items),
        items=exported_items,
    )


def _normalize_csv_row(row: dict[str | None, Any]) -> dict[str, Any]:
    """Normalize a csv.DictReader row into a JSON-serializable AuditEvent candidate."""
    cleaned: dict[str, Any] = {
        str(key): val for key, val in row.items() if key is not None and key != ""
    }
    raw_payload = cleaned.get("payload")
    if raw_payload is None or (isinstance(raw_payload, str) and not raw_payload.strip()):
        cleaned["payload"] = {}
    elif isinstance(raw_payload, str):
        try:
            decoded = json.loads(raw_payload)
            cleaned["payload"] = decoded
        except json.JSONDecodeError:
            # Preserve invalid JSON string so Pydantic routes row cleanly to quarantine.
            cleaned["payload"] = raw_payload
    return cleaned


def _parse_text_batch(raw_text: str, filename: str = "", content_type: str = "") -> list[Any]:
    """Parse raw text formatted as JSON array, JSONL lines, or CSV rows."""
    stripped = raw_text.lstrip("\ufeff \t\r\n").strip()
    if not stripped:
        return []

    is_csv_hint = "csv" in content_type or filename.lower().endswith(".csv")
    if not is_csv_hint and stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass

    first_line = stripped.splitlines()[0].strip()
    if is_csv_hint or not first_line.startswith("{"):
        reader = csv.DictReader(io.StringIO(raw_text.lstrip("\ufeff")))
        if reader.fieldnames is None:
            return []
        return [_normalize_csv_row(row) for row in reader]

    items: list[Any] = []
    for line in stripped.splitlines():
        line_clean = line.strip()
        if not line_clean:
            continue
        try:
            items.append(json.loads(line_clean))
        except json.JSONDecodeError:
            items.append({"raw_line": line_clean})
    return items


async def _extract_batch_items(request: Request) -> list[Any]:
    """Extract raw batch items from JSON list, multipart upload, or raw CSV/JSONL body."""
    content_type = (request.headers.get("content-type") or "").lower()

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            raise HTTPException(status_code=422, detail="Multipart batch requires a 'file' field")
        if isinstance(upload, str):
            return _parse_text_batch(upload, content_type=content_type)
        raw_bytes = await upload.read()
        filename = getattr(upload, "filename", "") or ""
        return _parse_text_batch(
            raw_bytes.decode("utf-8", errors="replace"),
            filename=filename,
            content_type=content_type,
        )

    if "application/json" in content_type:
        parsed = await parse_json_body(request)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict) and isinstance(parsed.get("events"), list):
            return parsed["events"]
        raise HTTPException(
            status_code=422,
            detail="JSON batch body must be a list of events or {'events': [...]}",
        )

    raw_bytes = await request.body()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    return _parse_text_batch(raw_text, content_type=content_type)


@router.post("/ingest/batch", response_model=BatchIngestSummary)
async def ingest_batch_events(
    request: Request,
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> BatchIngestSummary:
    """Ingest a batch of JSON, JSONL, or CSV events with quarantine and conflict tracking."""
    items = await _extract_batch_items(request)

    total = 0
    ingested = 0
    duplicate_ignored = 0
    conflicts = 0
    quarantined = 0

    for item in items:
        total += 1
        try:
            event = AuditEvent.model_validate(item)
        except ValidationError as exc:
            error_reason = format_validation_error(exc)
            q_row = QuarantinedEvent(
                tenant_id=context.tenant_id,
                raw_payload=item if isinstance(item, dict) else {"raw_item": item},
                error_reason=error_reason,
                source_hint=extract_source_hint(item),
                status="quarantined",
                created_at=utc_now(),
            )
            db.add(q_row)
            db.commit()
            quarantined += 1
            continue

        try:
            ingest_status, _row = persist_audit_event(db, event, tenant_id=context.tenant_id)
        except (IdempotencyConflictError, HTTPException):
            conflicts += 1
            continue

        if ingest_status == "ingested":
            ingested += 1
        else:
            duplicate_ignored += 1

    logger.info(
        "Batch ingest completed",
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "total": total,
                "ingested": ingested,
                "duplicate_ignored": duplicate_ignored,
                "conflicts": conflicts,
                "quarantined": quarantined,
            }
        },
    )
    return BatchIngestSummary(
        total=total,
        ingested=ingested,
        duplicate_ignored=duplicate_ignored,
        conflicts=conflicts,
        quarantined=quarantined,
    )
