"""Multi-tenant context extraction, RBAC enforcement, and immutable audit logging."""

from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models import AuditLog, utc_now

OperatorRole = Literal["field_tech", "ops_manager", "admin"]
VALID_ROLES: tuple[OperatorRole, ...] = ("field_tech", "ops_manager", "admin")


class OperatorContext(BaseModel):
    """Authenticated tenant and role context derived from request headers."""

    tenant_id: str = Field(..., min_length=1, max_length=64)
    role: OperatorRole
    operator_id: str = Field(..., min_length=1, max_length=128)


def get_operator_context(
    x_tenant_id: str = Header(default="default_tenant", alias="X-Tenant-ID"),
    x_operator_role: str = Header(default="ops_manager", alias="X-Operator-Role"),
    x_operator_id: str = Header(default="system-operator", alias="X-Operator-ID"),
) -> OperatorContext:
    """Resolve and validate tenant ID and operator RBAC role from HTTP headers."""
    tenant = x_tenant_id.strip()
    if not tenant:
        raise HTTPException(status_code=400, detail="X-Tenant-ID header cannot be empty")

    role_normalized = x_operator_role.strip().lower()
    if role_normalized not in VALID_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Unsupported operator role '{x_operator_role}'. Must be one of {VALID_ROLES}.",
        )

    operator = x_operator_id.strip() or "system-operator"
    return OperatorContext(
        tenant_id=tenant,
        role=role_normalized,  # type: ignore[arg-type]
        operator_id=operator,
    )


def require_roles(*allowed_roles: OperatorRole) -> Callable[[OperatorContext], OperatorContext]:
    """Build a FastAPI dependency that enforces RBAC role membership."""

    def _dependency(
        context: OperatorContext = Depends(get_operator_context),
    ) -> OperatorContext:
        if context.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Role '{context.role}' is not authorized for this action. "
                    f"Required: {list(allowed_roles)}."
                ),
            )
        return context

    return _dependency


def record_audit_log(
    db: Session,
    context: OperatorContext,
    action: str,
    resource_type: str,
    resource_id: str | int,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable RBAC audit trail record within the active DB session."""
    entry = AuditLog(
        tenant_id=context.tenant_id,
        actor_role=context.role,
        actor_id=context.operator_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        details=details or {},
        created_at=utc_now(),
    )
    db.add(entry)
    return entry
