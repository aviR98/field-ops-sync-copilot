"""Outbound legacy ERP transactional outbox and circuit-breaker endpoints."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ErpSyncJob
from app.schemas import ErpOutboxListResponse, serialize_erp_job
from app.security import OperatorContext, record_audit_log, require_roles
from app.services.erp_sync import (
    ErpDispatchSummary,
    dispatch_pending_erp_syncs,
    erp_circuit_breaker,
)

router = APIRouter(prefix="/erp-sync", tags=["erp-sync"])


@router.get("/outbox", response_model=ErpOutboxListResponse)
def list_erp_outbox(
    status: Literal["pending", "synced", "retry_scheduled", "failed"] | None = Query(
        default=None,
        description="Optional filter by ERP outbox job status.",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> ErpOutboxListResponse:
    """List tenant-scoped outbound legacy ERP sync jobs."""
    base_stmt = select(ErpSyncJob).where(ErpSyncJob.tenant_id == context.tenant_id)
    count_stmt = select(func.count(ErpSyncJob.id)).where(ErpSyncJob.tenant_id == context.tenant_id)

    if status is not None:
        base_stmt = base_stmt.where(ErpSyncJob.status == status)
        count_stmt = count_stmt.where(ErpSyncJob.status == status)

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        base_stmt.order_by(ErpSyncJob.created_at.desc(), ErpSyncJob.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return ErpOutboxListResponse(
        items=[serialize_erp_job(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/dispatch", response_model=ErpDispatchSummary)
def trigger_erp_dispatch(
    limit: int = Query(default=50, ge=1, le=500),
    ignore_backoff: bool = Query(default=False),
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> ErpDispatchSummary:
    """Dispatch pending ERP outbox jobs for the tenant and record an RBAC audit log."""
    summary = dispatch_pending_erp_syncs(
        db=db,
        tenant_id=context.tenant_id,
        limit=limit,
        ignore_backoff=ignore_backoff,
    )
    record_audit_log(
        db=db,
        context=context,
        action="erp_dispatch",
        resource_type="erp_sync_outbox",
        resource_id=context.tenant_id,
        details=summary.model_dump(),
    )
    db.commit()
    return summary


@router.get("/circuit")
def get_erp_circuit_status(
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
) -> dict[str, object]:
    """Return current tenant-isolated legacy ERP circuit breaker state and failure count."""
    breaker = erp_circuit_breaker.for_tenant(context.tenant_id)
    return {
        "tenant_id": context.tenant_id,
        "state": breaker.state,
        "consecutive_failures": breaker.consecutive_failures,
        "failure_threshold": breaker.failure_threshold,
    }
