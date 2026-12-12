"""Pre-LLM PII-safe extraction and HITL review queue endpoints."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.tenants import get_or_default_tenant_config
from app.db import get_db
from app.logging_config import logger
from app.models import ExtractedInsight, ProcessedEvent, TenantConfig, utc_now
from app.schemas import (
    ExtractedInsightRecord,
    ReviewDecisionRequest,
    ReviewQueueResponse,
    serialize_insight,
)
from app.security import (
    OperatorContext,
    get_operator_context,
    rate_limit,
    record_audit_log,
    require_roles,
)
from app.services.alerts import maybe_send_hitl_alert
from app.services.erp_sync import enqueue_erp_sync
from app.services.extractor import extract_work_order
from app.services.pii_redactor import redact_pii
from app.services.schema_templates import get_active_schema_definition
from app.services.usage import record_tenant_usage

router = APIRouter(tags=["extraction"])
_extract_rate_limit = Depends(rate_limit("extract", "RATE_LIMIT_EXTRACT_PER_MIN", 120))


@router.post(
    "/events/{event_id}/extract",
    response_model=ExtractedInsightRecord,
    dependencies=[_extract_rate_limit],
)
def extract_event_insight(
    event_id: int,
    force: bool = Query(default=False, description="Re-run extraction if insight already exists."),
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> ExtractedInsightRecord:
    """Run pre-LLM PII scrubbing and grounded structured extraction for a tenant's event."""
    if force and context.role not in ("ops_manager", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Only ops_manager or admin can force re-extraction",
        )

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
        return serialize_insight(existing)

    persisted_cfg = db.get(TenantConfig, context.tenant_id)
    tenant_cfg = persisted_cfg or get_or_default_tenant_config(db, context.tenant_id)
    active_schema = get_active_schema_definition(db, context.tenant_id)
    redaction = redact_pii(event.raw_notes)
    work_order = extract_work_order(
        redaction.redacted_text,
        payload=event.payload,
        confidence_threshold=tenant_cfg.auto_approve_confidence,
        financial_threshold_inr=tenant_cfg.financial_escalation_threshold_inr,
        llm_provider=persisted_cfg.llm_provider if persisted_cfg is not None else None,
        schema_definition=active_schema,
    )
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

    record_tenant_usage(db, context.tenant_id, ai_extractions=1)
    db.commit()
    db.refresh(insight)
    if insight.review_status == "auto_approved":
        enqueue_erp_sync(db, event=event, insight=insight)
        db.commit()
    elif insight.review_status == "needs_review":
        maybe_send_hitl_alert(
            tenant_cfg.slack_alert_webhook_url,
            tenant_id=context.tenant_id,
            site_code=event.site_code,
            event_id=event.id,
            insight_id=insight.id,
            redacted_notes=insight.redacted_notes,
            structured_data=insight.structured_data,
            confidence_score=insight.confidence_score,
            financial_threshold_inr=tenant_cfg.financial_escalation_threshold_inr,
            requires_human_review=True,
        )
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
    return serialize_insight(insight)


@router.get("/review-queue", response_model=ReviewQueueResponse)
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
        items=[serialize_insight(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/review-queue/{insight_id}/decision", response_model=ExtractedInsightRecord)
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

    if payload.decision == "approved":
        event = db.scalar(
            select(ProcessedEvent).where(
                ProcessedEvent.id == insight.event_id,
                ProcessedEvent.tenant_id == context.tenant_id,
            )
        )
        if event is not None:
            enqueue_erp_sync(db, event=event, insight=insight)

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
    return serialize_insight(insight)
