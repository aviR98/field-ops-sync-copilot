"""Core FastAPI application: durable ingestion, quarantine, AI extraction, hybrid RAG, RBAC."""

import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, init_db
from app.models import AuditLog, ExtractedInsight, ProcessedEvent, QuarantinedEvent, utc_now
from app.security import OperatorContext, get_operator_context, record_audit_log, require_roles
from app.services.extractor import extract_work_order
from app.services.hybrid_search import HybridSearchHit, hybrid_search
from app.services.pii_redactor import redact_pii


class JsonFormatter(logging.Formatter):
    """Format log records as single-line structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a log record into a JSON string."""
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        event_data = getattr(record, "event_data", None)
        if isinstance(event_data, dict):
            payload.update(event_data)
        return json.dumps(payload, default=str)


def _configure_logger() -> logging.Logger:
    """Create a structured JSON logger for ingestion, extraction, and audit events."""
    configured_logger = logging.getLogger("field_ops_sync_copilot")
    if not configured_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        configured_logger.addHandler(handler)
    configured_logger.setLevel(logging.INFO)
    configured_logger.propagate = False
    return configured_logger


logger = _configure_logger()


class HealthResponse(BaseModel):
    """Response schema for service health checks."""

    status: Literal["ok"]
    service: str
    timestamp: str


class AuditEvent(BaseModel):
    """Inbound field audit payload submitted by offline-capable mobile clients."""

    idempotency_key: str = Field(
        ...,
        min_length=1,
        description="Client-generated unique key used to deduplicate offline retries.",
    )
    device_id: str = Field(
        ...,
        min_length=1,
        description="Identifier of the mobile device originating the audit event.",
    )
    site_code: str = Field(
        ...,
        min_length=1,
        description="Target facility or job-site identifier.",
    )
    raw_notes: str = Field(
        default="",
        description="Unstructured technician notes captured during inspection.",
    )
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary structured telemetry or form fields from the client.",
    )


class ProcessedEventRecord(BaseModel):
    """Serialized representation of a persisted ProcessedEvent row."""

    id: int
    tenant_id: str
    idempotency_key: str
    device_id: str
    site_code: str
    raw_notes: str
    payload: dict[str, Any]
    ingested_at: str


class IngestResponse(BaseModel):
    """Response schema for valid or deduplicated event ingestion."""

    status: Literal["ingested", "duplicate_ignored"]
    idempotency_key: str
    received_at: str
    record: ProcessedEventRecord


class QuarantineAcceptedResponse(BaseModel):
    """Response schema when a schema-drifted event is routed to dead-letter quarantine."""

    status: Literal["quarantined"]
    quarantine_id: int
    error_reason: str


class EventsListResponse(BaseModel):
    """Paginated response for processed events."""

    items: list[ProcessedEventRecord]
    total: int
    limit: int
    offset: int


class QuarantinedEventRecord(BaseModel):
    """Serialized representation of a QuarantinedEvent row."""

    id: int
    tenant_id: str
    raw_payload: Any
    error_reason: str
    source_hint: str | None
    status: Literal["quarantined", "replayed"]
    created_at: str
    replayed_at: str | None


class QuarantineListResponse(BaseModel):
    """Paginated response for quarantined dead-letter events."""

    items: list[QuarantinedEventRecord]
    total: int
    limit: int
    offset: int


class ReplayResponse(BaseModel):
    """Response schema after patching and replaying a quarantined event."""

    status: Literal["replayed"]
    quarantine_id: int
    ingest_status: Literal["ingested", "duplicate_ignored"]
    record: ProcessedEventRecord


class ExtractedInsightRecord(BaseModel):
    """Serialized representation of a PII-scrubbed ExtractedInsight row."""

    id: int
    event_id: int
    tenant_id: str
    redacted_notes: str
    pii_redacted_count: int
    structured_data: dict[str, Any]
    confidence_score: float
    review_status: Literal["auto_approved", "needs_review", "approved", "rejected"]
    created_at: str
    reviewed_at: str | None = None


class ReviewQueueResponse(BaseModel):
    """Paginated response for human-in-the-loop extracted insights queue."""

    items: list[ExtractedInsightRecord]
    total: int
    limit: int
    offset: int


class ReviewDecisionRequest(BaseModel):
    """Operator decision payload for approving or rejecting an extracted insight."""

    decision: Literal["approved", "rejected"]
    reviewer_note: str = Field(default="", max_length=500)


class HybridSearchResponse(BaseModel):
    """Response schema for tenant-isolated hybrid retrieval."""

    query: str
    tenant_id: str
    total: int
    hits: list[HybridSearchHit]


class AuditLogRecord(BaseModel):
    """Serialized immutable RBAC audit log record."""

    id: int
    tenant_id: str
    actor_role: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: str
    details: dict[str, Any]
    created_at: str


class AuditLogListResponse(BaseModel):
    """Paginated response for tenant-scoped RBAC audit logs."""

    items: list[AuditLogRecord]
    total: int
    limit: int
    offset: int


class ExportEventsResponse(BaseModel):
    """Tenant-scoped redacted events export payload."""

    tenant_id: str
    exported_count: int
    items: list[ProcessedEventRecord]


class TenantMetricsResponse(BaseModel):
    """Real-time operational telemetry counts for a single tenant."""

    tenant_id: str
    processed_events_total: int
    quarantined_open_total: int
    quarantined_replayed_total: int
    insights_total: int
    insights_needs_review_total: int
    insights_auto_approved_total: int
    insights_approved_total: int
    insights_rejected_total: int
    total_pii_redacted: int


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables on startup unless tests override get_db."""
    if get_db not in fastapi_app.dependency_overrides:
        init_db()
    yield


app = FastAPI(
    title="Field Ops & Legacy ERP Sync Copilot",
    description="Idempotent ingestion, dead-letter quarantine, PII-safe AI extraction, hybrid RAG",
    version="0.4.0",
    lifespan=lifespan,
)

_raw_cors = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in _raw_cors.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _to_utc_iso(dt: datetime) -> str:
    """Normalize naive or aware datetimes to UTC ISO-8601 strings."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _serialize_processed(row: ProcessedEvent) -> ProcessedEventRecord:
    """Convert a ProcessedEvent ORM row to its Pydantic response schema."""
    return ProcessedEventRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        idempotency_key=row.idempotency_key,
        device_id=row.device_id,
        site_code=row.site_code,
        raw_notes=row.raw_notes,
        payload=row.payload,
        ingested_at=_to_utc_iso(row.ingested_at),
    )


def _serialize_quarantined(row: QuarantinedEvent) -> QuarantinedEventRecord:
    """Convert a QuarantinedEvent ORM row to its Pydantic response schema."""
    normalized_status: Literal["quarantined", "replayed"] = (
        "replayed" if row.status == "replayed" else "quarantined"
    )
    return QuarantinedEventRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        raw_payload=row.raw_payload,
        error_reason=row.error_reason,
        source_hint=row.source_hint,
        status=normalized_status,
        created_at=_to_utc_iso(row.created_at),
        replayed_at=_to_utc_iso(row.replayed_at) if row.replayed_at is not None else None,
    )


def _serialize_insight(row: ExtractedInsight) -> ExtractedInsightRecord:
    """Convert an ExtractedInsight ORM row to its Pydantic response schema."""
    valid_statuses: tuple[
        Literal["auto_approved", "needs_review", "approved", "rejected"], ...
    ] = ("auto_approved", "needs_review", "approved", "rejected")
    normalized_status: Literal["auto_approved", "needs_review", "approved", "rejected"] = (
        row.review_status if row.review_status in valid_statuses else "needs_review"  # type: ignore[assignment]
    )
    return ExtractedInsightRecord(
        id=row.id,
        event_id=row.event_id,
        tenant_id=row.tenant_id,
        redacted_notes=row.redacted_notes,
        pii_redacted_count=row.pii_redacted_count,
        structured_data=row.structured_data,
        confidence_score=row.confidence_score,
        review_status=normalized_status,
        created_at=_to_utc_iso(row.created_at),
        reviewed_at=_to_utc_iso(row.reviewed_at) if row.reviewed_at is not None else None,
    )


def _serialize_audit_log(row: AuditLog) -> AuditLogRecord:
    """Convert an AuditLog ORM row to its Pydantic response schema."""
    return AuditLogRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        actor_role=row.actor_role,
        actor_id=row.actor_id,
        action=row.action,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        details=row.details,
        created_at=_to_utc_iso(row.created_at),
    )


def _format_validation_error(exc: ValidationError) -> str:
    """Format Pydantic validation errors into a concise human-readable reason."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "body"
        parts.append(f"{loc}: {err.get('msg', 'validation failed')}")
    return "; ".join(parts)


def _extract_source_hint(raw_body: Any) -> str | None:
    """Extract a best-effort source identifier from unvalidated JSON payloads."""
    if not isinstance(raw_body, dict):
        return None
    for key in ("site_code", "device_id", "idempotency_key"):
        val = raw_body.get(key)
        if isinstance(val, str) and val.strip():
            return f"{key}={val.strip()[:200]}"
    return None


def _persist_audit_event(
    db: Session,
    event: AuditEvent,
    tenant_id: str,
) -> tuple[Literal["ingested", "duplicate_ignored"], ProcessedEvent]:
    """Insert a new ProcessedEvent or return existing row on duplicate idempotency_key."""
    existing = db.scalar(
        select(ProcessedEvent).where(ProcessedEvent.idempotency_key == event.idempotency_key)
    )
    if existing is not None:
        if existing.tenant_id != tenant_id:
            raise HTTPException(
                status_code=409,
                detail="idempotency_key already claimed under another tenant",
            )
        return "duplicate_ignored", existing

    record = ProcessedEvent(
        tenant_id=tenant_id,
        idempotency_key=event.idempotency_key,
        device_id=event.device_id,
        site_code=event.site_code,
        raw_notes=event.raw_notes,
        payload=event.payload,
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
        return "duplicate_ignored", concurrent


async def _parse_json_body(request: Request) -> Any:
    """Parse raw request JSON or raise HTTP 422 on malformed syntax."""
    try:
        return await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid JSON payload: {exc}") from exc


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health_check() -> HealthResponse:
    """Return service liveness metadata and current UTC timestamp."""
    return HealthResponse(
        status="ok",
        service="field-ops-sync-copilot",
        timestamp=utc_now().isoformat(),
    )


@app.get("/metrics", response_model=TenantMetricsResponse, tags=["system"])
def get_tenant_metrics(
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> TenantMetricsResponse:
    """Return real-time ingestion, quarantine, and HITL extraction metrics for a tenant."""
    tid = context.tenant_id
    processed_total = int(
        db.scalar(select(func.count(ProcessedEvent.id)).where(ProcessedEvent.tenant_id == tid))
        or 0
    )
    q_open = int(
        db.scalar(
            select(func.count(QuarantinedEvent.id)).where(
                QuarantinedEvent.tenant_id == tid,
                QuarantinedEvent.status == "quarantined",
            )
        )
        or 0
    )
    q_replayed = int(
        db.scalar(
            select(func.count(QuarantinedEvent.id)).where(
                QuarantinedEvent.tenant_id == tid,
                QuarantinedEvent.status == "replayed",
            )
        )
        or 0
    )
    insights_total = int(
        db.scalar(select(func.count(ExtractedInsight.id)).where(ExtractedInsight.tenant_id == tid))
        or 0
    )
    needs_review = int(
        db.scalar(
            select(func.count(ExtractedInsight.id)).where(
                ExtractedInsight.tenant_id == tid,
                ExtractedInsight.review_status == "needs_review",
            )
        )
        or 0
    )
    auto_approved = int(
        db.scalar(
            select(func.count(ExtractedInsight.id)).where(
                ExtractedInsight.tenant_id == tid,
                ExtractedInsight.review_status == "auto_approved",
            )
        )
        or 0
    )
    approved = int(
        db.scalar(
            select(func.count(ExtractedInsight.id)).where(
                ExtractedInsight.tenant_id == tid,
                ExtractedInsight.review_status == "approved",
            )
        )
        or 0
    )
    rejected = int(
        db.scalar(
            select(func.count(ExtractedInsight.id)).where(
                ExtractedInsight.tenant_id == tid,
                ExtractedInsight.review_status == "rejected",
            )
        )
        or 0
    )
    total_pii = int(
        db.scalar(
            select(func.coalesce(func.sum(ExtractedInsight.pii_redacted_count), 0)).where(
                ExtractedInsight.tenant_id == tid
            )
        )
        or 0
    )

    return TenantMetricsResponse(
        tenant_id=tid,
        processed_events_total=processed_total,
        quarantined_open_total=q_open,
        quarantined_replayed_total=q_replayed,
        insights_total=insights_total,
        insights_needs_review_total=needs_review,
        insights_auto_approved_total=auto_approved,
        insights_approved_total=approved,
        insights_rejected_total=rejected,
        total_pii_redacted=total_pii,
    )


@app.post(
    "/ingest",
    response_model=IngestResponse,
    responses={202: {"model": QuarantineAcceptedResponse}},
    tags=["ingestion"],
)
async def ingest_audit_event(
    request: Request,
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> IngestResponse | JSONResponse:
    """Ingest valid audit events once per tenant and quarantine schema-drifted payloads."""
    raw_body = await _parse_json_body(request)

    try:
        event = AuditEvent.model_validate(raw_body)
    except ValidationError as exc:
        error_reason = _format_validation_error(exc)
        quarantined = QuarantinedEvent(
            tenant_id=context.tenant_id,
            raw_payload=raw_body,
            error_reason=error_reason,
            source_hint=_extract_source_hint(raw_body),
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

    status, row = _persist_audit_event(db, event, tenant_id=context.tenant_id)
    serialized = _serialize_processed(row)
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


@app.get("/events", response_model=EventsListResponse, tags=["ingestion"])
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
        items=[_serialize_processed(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@app.get("/events/export", response_model=ExportEventsResponse, tags=["ingestion"])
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
        serialized = _serialize_processed(row)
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


@app.get("/quarantine", response_model=QuarantineListResponse, tags=["quarantine"])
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
        items=[_serialize_quarantined(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@app.post(
    "/quarantine/{quarantine_id}/replay",
    response_model=ReplayResponse,
    tags=["quarantine"],
)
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

    patched_body = await _parse_json_body(request)
    try:
        event = AuditEvent.model_validate(patched_body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=_format_validation_error(exc)) from exc

    ingest_status, processed_row = _persist_audit_event(db, event, tenant_id=context.tenant_id)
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
        record=_serialize_processed(processed_row),
    )


@app.post(
    "/events/{event_id}/extract",
    response_model=ExtractedInsightRecord,
    tags=["extraction"],
)
def extract_event_insight(
    event_id: int,
    force: bool = Query(default=False, description="Re-run extraction if insight already exists."),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> ExtractedInsightRecord:
    """Run pre-LLM PII scrubbing and grounded structured extraction for a tenant's event."""
    event = db.scalar(
        select(ProcessedEvent).where(
            ProcessedEvent.id == event_id,
            ProcessedEvent.tenant_id == context.tenant_id,
        )
    )
    if event is None:
        raise HTTPException(status_code=404, detail=f"Processed event {event_id} not found")

    existing = db.scalar(
        select(ExtractedInsight).where(
            ExtractedInsight.event_id == event_id,
            ExtractedInsight.tenant_id == context.tenant_id,
        )
    )
    if existing is not None and not force:
        return _serialize_insight(existing)

    redaction = redact_pii(event.raw_notes)
    work_order = extract_work_order(redaction.redacted_text, payload=event.payload)
    review_status = "needs_review" if work_order.requires_human_review else "auto_approved"

    if existing is not None:
        existing.redacted_notes = redaction.redacted_text
        existing.pii_redacted_count = redaction.redaction_count
        existing.structured_data = work_order.model_dump()
        existing.confidence_score = work_order.confidence_score
        existing.review_status = review_status
        existing.reviewed_at = None
        insight = existing
    else:
        insight = ExtractedInsight(
            event_id=event.id,
            tenant_id=context.tenant_id,
            redacted_notes=redaction.redacted_text,
            pii_redacted_count=redaction.redaction_count,
            structured_data=work_order.model_dump(),
            confidence_score=work_order.confidence_score,
            review_status=review_status,
            created_at=utc_now(),
        )
        db.add(insight)

    db.commit()
    db.refresh(insight)
    logger.info(
        "Event insight extracted",
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "event_id": event.id,
                "insight_id": insight.id,
                "pii_redacted_count": insight.pii_redacted_count,
                "confidence_score": insight.confidence_score,
                "review_status": insight.review_status,
            }
        },
    )
    return _serialize_insight(insight)


@app.get("/review-queue", response_model=ReviewQueueResponse, tags=["extraction"])
def list_review_queue(
    status: Literal["needs_review", "auto_approved", "approved", "rejected", "all"] = Query(
        default="needs_review",
        description="Filter insights by review_status (use 'all' for full list).",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> ReviewQueueResponse:
    """Return paginated tenant-scoped extracted insights in the HITL queue."""
    base_stmt = select(ExtractedInsight).where(ExtractedInsight.tenant_id == context.tenant_id)
    count_stmt = select(func.count(ExtractedInsight.id)).where(
        ExtractedInsight.tenant_id == context.tenant_id
    )

    if status != "all":
        base_stmt = base_stmt.where(ExtractedInsight.review_status == status)
        count_stmt = count_stmt.where(ExtractedInsight.review_status == status)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        base_stmt.order_by(ExtractedInsight.created_at.desc(), ExtractedInsight.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return ReviewQueueResponse(
        items=[_serialize_insight(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@app.post(
    "/review-queue/{insight_id}/decision",
    response_model=ExtractedInsightRecord,
    tags=["extraction"],
)
def submit_review_decision(
    insight_id: int,
    payload: ReviewDecisionRequest,
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> ExtractedInsightRecord:
    """Record an ops_manager/admin HITL approval or rejection and write an AuditLog."""
    insight = db.scalar(
        select(ExtractedInsight).where(
            ExtractedInsight.id == insight_id,
            ExtractedInsight.tenant_id == context.tenant_id,
        )
    )
    if insight is None:
        raise HTTPException(status_code=404, detail=f"Insight {insight_id} not found")

    previous_status = insight.review_status
    insight.review_status = payload.decision
    insight.reviewed_at = utc_now()

    record_audit_log(
        db=db,
        context=context,
        action="review_decision",
        resource_type="extracted_insights",
        resource_id=insight.id,
        details={
            "previous_status": previous_status,
            "decision": payload.decision,
            "reviewer_note": payload.reviewer_note,
        },
    )
    db.commit()
    db.refresh(insight)

    logger.info(
        "HITL review decision recorded",
        extra={
            "event_data": {
                "tenant_id": context.tenant_id,
                "insight_id": insight.id,
                "decision": payload.decision,
                "actor_role": context.role,
            }
        },
    )
    return _serialize_insight(insight)


@app.get("/search", response_model=HybridSearchResponse, tags=["search"])
def search_events(
    q: str = Query(..., min_length=1, description="Search query (SKUs, site codes, or concepts)."),
    site_code: str | None = Query(default=None, description="Optional site_code filter."),
    limit: int = Query(default=10, ge=1, le=100),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> HybridSearchResponse:
    """Run tenant-isolated hybrid BM25 lexical + semantic vector search with RRF."""
    hits = hybrid_search(
        db=db,
        tenant_id=context.tenant_id,
        query=q,
        site_code=site_code,
        limit=limit,
    )
    return HybridSearchResponse(
        query=q,
        tenant_id=context.tenant_id,
        total=len(hits),
        hits=hits,
    )


@app.get("/audit-logs", response_model=AuditLogListResponse, tags=["security"])
def list_audit_logs(
    action: str | None = Query(default=None, description="Optional audit action filter."),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Return immutable RBAC audit log entries scoped to the caller's tenant."""
    base_stmt = select(AuditLog).where(AuditLog.tenant_id == context.tenant_id)
    count_stmt = select(func.count(AuditLog.id)).where(AuditLog.tenant_id == context.tenant_id)

    if action is not None:
        base_stmt = base_stmt.where(AuditLog.action == action)
        count_stmt = count_stmt.where(AuditLog.action == action)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        base_stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return AuditLogListResponse(
        items=[_serialize_audit_log(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
