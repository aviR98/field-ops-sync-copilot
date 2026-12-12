"""Immutable RBAC audit trail endpoint."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog
from app.schemas import AuditLogListResponse, serialize_audit_log
from app.security import OperatorContext, require_roles

router = APIRouter(tags=["security"])


@router.get("/audit-logs", response_model=AuditLogListResponse)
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
        items=[serialize_audit_log(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
