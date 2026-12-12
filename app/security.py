"""Multi-tenant JWT/OIDC authentication, RBAC enforcement, and immutable audit logging."""

import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import jwt
from fastapi import Depends, Header, HTTPException
from jwt import InvalidTokenError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models import AuditLog, utc_now

OperatorRole = Literal["field_tech", "ops_manager", "admin"]
VALID_ROLES: tuple[OperatorRole, ...] = ("field_tech", "ops_manager", "admin")

_DEV_FALLBACK_SECRET = "dev-only-local-jwt-secret-change-in-prod"


class OperatorContext(BaseModel):
    """Authenticated tenant and role context derived from JWT or local dev headers."""

    tenant_id: str = Field(..., min_length=1, max_length=64)
    role: OperatorRole
    operator_id: str = Field(..., min_length=1, max_length=128)
    auth_scheme: Literal["jwt", "dev_headers"] = "dev_headers"


def get_auth_mode() -> Literal["jwt", "dev_headers"]:
    """Resolve auth mode from environment ('jwt' enforces strict Bearer tokens)."""
    mode = os.getenv("AUTH_MODE", "dev_headers").strip().lower()
    return "jwt" if mode == "jwt" else "dev_headers"


def _resolve_jwt_key(for_signing: bool = False) -> str:
    """Resolve JWT signing/verification secret or public key from environment."""
    if not for_signing:
        public_key = os.getenv("JWT_PUBLIC_KEY", "").strip()
        if public_key:
            return public_key

    secret = os.getenv("JWT_SECRET", "").strip()
    if secret:
        return secret

    if get_auth_mode() == "jwt":
        raise HTTPException(
            status_code=500,
            detail=(
                "Server misconfiguration: JWT_SECRET or JWT_PUBLIC_KEY required "
                "when AUTH_MODE=jwt"
            ),
        )
    return _DEV_FALLBACK_SECRET


def create_access_token(
    tenant_id: str,
    role: OperatorRole,
    operator_id: str = "system-operator",
    expires_minutes: int = 60,
    secret: str | None = None,
) -> str:
    """Mint a signed HS256 JWT carrying tenant_id, role, and sub claims."""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": operator_id,
        "tenant_id": tenant_id,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    issuer = os.getenv("JWT_ISSUER", "").strip()
    audience = os.getenv("JWT_AUDIENCE", "").strip()
    if issuer:
        payload["iss"] = issuer
    if audience:
        payload["aud"] = audience

    signing_key = secret or _resolve_jwt_key(for_signing=True)
    return jwt.encode(payload, signing_key, algorithm="HS256")


def decode_bearer_token(token: str) -> OperatorContext:
    """Cryptographically verify a Bearer JWT and extract tenant/role claims."""
    key = _resolve_jwt_key(for_signing=False)
    algorithms = [os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256"]
    issuer = os.getenv("JWT_ISSUER", "").strip() or None
    audience = os.getenv("JWT_AUDIENCE", "").strip() or None

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=algorithms,
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "sub"]},
        )
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=401,
            detail=f"Invalid or expired Bearer token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    tenant = str(claims.get("tenant_id", "")).strip()
    role_raw = str(claims.get("role", "")).strip().lower()
    operator_id = str(claims.get("sub", "")).strip()

    if not tenant or not operator_id:
        raise HTTPException(
            status_code=401,
            detail="Token missing required 'tenant_id' or 'sub' claim",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if role_raw not in VALID_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Unsupported operator role '{role_raw}' in token",
        )

    return OperatorContext(
        tenant_id=tenant,
        role=role_raw,  # type: ignore[arg-type]
        operator_id=operator_id,
        auth_scheme="jwt",
    )


def get_operator_context(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_tenant_id: str = Header(default="default_tenant", alias="X-Tenant-ID"),
    x_operator_role: str = Header(default="ops_manager", alias="X-Operator-Role"),
    x_operator_id: str = Header(default="system-operator", alias="X-Operator-ID"),
) -> OperatorContext:
    """Resolve authenticated OperatorContext from Bearer JWT or dev headers."""
    if authorization is not None and authorization.strip():
        scheme, _, token = authorization.strip().partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=401,
                detail="Authorization header must use Bearer <token> format",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return decode_bearer_token(token.strip())

    if get_auth_mode() == "jwt":
        raise HTTPException(
            status_code=401,
            detail="Missing Authorization Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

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
        auth_scheme="dev_headers",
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
        details={**(details or {}), "auth_scheme": context.auth_scheme},
        created_at=utc_now(),
    )
    db.add(entry)
    return entry
