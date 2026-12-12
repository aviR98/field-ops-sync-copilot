"""System liveness and per-tenant telemetry endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ErpSyncJob, ExtractedInsight, ProcessedEvent, QuarantinedEvent, utc_now
from app.schemas import HealthResponse, TenantMetricsResponse
from app.security import OperatorContext, get_operator_context

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service liveness metadata and current UTC timestamp."""
    return HealthResponse(
        status="ok",
        service="field-ops-sync-copilot",
        timestamp=utc_now().isoformat(),
    )


@router.get("/metrics", response_model=TenantMetricsResponse)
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
    erp_pending = int(
        db.scalar(
            select(func.count(ErpSyncJob.id)).where(
                ErpSyncJob.tenant_id == tid,
                ErpSyncJob.status.in_(("pending", "retry_scheduled")),
            )
        )
        or 0
    )
    erp_synced = int(
        db.scalar(
            select(func.count(ErpSyncJob.id)).where(
                ErpSyncJob.tenant_id == tid,
                ErpSyncJob.status == "synced",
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
        erp_pending_total=erp_pending,
        erp_synced_total=erp_synced,
    )
