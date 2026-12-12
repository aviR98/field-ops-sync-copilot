"""Multi-tenant JWT, scoped API-key auth, RBAC enforcement, and immutable audit logging."""

import hashlib
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import jwt
from fastapi import Depends, Header, HTTPException, Request
from jwt import InvalidTokenError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, TenantApiKey, utc_now

OperatorRole = Literal["field_tech", "ops_manager", "admin"]
VALID_ROLES: tuple[OperatorRole, ...] = ("field_tech", "ops_manager", "admin")

_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)
_PLACEHOLDER_SECRET_MARKERS: tuple[str, ...] = (
    "replace-with-",
    "change-in-prod",
    "change-me",
    "dev-only-",
)
_ALLOWED_JWT_ALGORITHMS: frozenset[str] = frozenset(
    {"HS256", "HS384", "HS512", "RS256", "RS384", "RS512", "ES256", "ES384"}
)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by scope and client/tenant."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int = 60) -> None:
        """Raise HTTP 429 if requests in the sliding window exceed max_requests."""
        if max_requests <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Retry shortly.",
                    headers={"Retry-After": str(window_seconds)},
                )
            bucket.append(now)

    def reset(self) -> None:
        """Clear all rate-limit counters (for isolated test suites)."""
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def rate_limit(scope: str, env_var: str, default_per_minute: int) -> Callable[[Request], None]:
    """Build a FastAPI dependency enforcing per-IP sliding-window rate limits."""

    def _dependency(request: Request) -> None:
        if os.getenv("RATE_LIMIT_DISABLED", "").strip().lower() == "true":
            return
        raw_limit = os.getenv(env_var, "").strip()
        try:
            limit = int(raw_limit) if raw_limit else default_per_minute
        except ValueError:
            limit = default_per_minute
        client_host = request.client.host if request.client else "unknown"
        rate_limiter.check(f"{scope}:{client_host}", max_requests=limit, window_seconds=60)

    return _dependency


class OperatorContext(BaseModel):
    """Authenticated tenant and role context derived from JWT, API key, or dev headers."""

    tenant_id: str = Field(..., min_length=1, max_length=64)
    role: OperatorRole
    operator_id: str = Field(..., min_length=1, max_length=128)
    auth_scheme: Literal["jwt", "api_key", "dev_headers"] = "dev_headers"


def is_production_env() -> bool:
    """Return True when deployment environment indicates staging or production."""
    env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    return env in ("prod", "production", "staging")


def get_auth_mode() -> Literal["jwt", "dev_headers"]:
    """Resolve auth mode; fail closed to 'jwt' in staging/production environments."""
    if is_production_env():
        return "jwt"
    mode = os.getenv("AUTH_MODE", "dev_headers").strip().lower()
    return "jwt" if mode == "jwt" else "dev_headers"


def hash_api_key(raw_key: str) -> str:
    """Compute SHA-256 hex digest for storing and verifying scoped API keys."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _is_weak_secret(secret: str) -> bool:
    """Detect short or default placeholder JWT secrets."""
    lowered = secret.lower()
    return len(secret) < 32 or any(marker in lowered for marker in _PLACEHOLDER_SECRET_MARKERS)


def _resolve_jwt_key(for_signing: bool = False) -> str:
    """Resolve JWT signing/verification secret or public key from environment."""
    strict = get_auth_mode() == "jwt"
    if not for_signing:
        public_key = os.getenv("JWT_PUBLIC_KEY", "").strip()
        if public_key:
            return public_key

    secret = os.getenv("JWT_SECRET", "").strip()
    if secret:
        if strict and _is_weak_secret(secret):
            raise HTTPException(
                status_code=500,
                detail=(
                    "Server misconfiguration: JWT_SECRET must be >= 32 random chars "
                    "and not a default placeholder when AUTH_MODE=jwt"
                ),
            )
        return secret

    if strict:
        raise HTTPException(
            status_code=500,
            detail=(
                "Server misconfiguration: JWT_SECRET or JWT_PUBLIC_KEY required "
                "when AUTH_MODE=jwt"
            ),
        )
    return _EPHEMERAL_DEV_SECRET


def create_access_token(
    tenant_id: str,
    role: OperatorRole,
    operator_id: str = "system-operator",
    expires_minutes: int = 60,
    secret: str | None = None,
) -> str:
    """Mint a signed HS256 JWT carrying tenant_id, role, sub, and jti claims."""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": operator_id,
        "tenant_id": tenant_id,
        "role": role,
        "jti": secrets.token_urlsafe(16),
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
    alg = (os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256").upper()
    if alg not in _ALLOWED_JWT_ALGORITHMS:
        raise HTTPException(status_code=500, detail="Unsupported JWT_ALGORITHM configuration")
    if os.getenv("JWT_PUBLIC_KEY", "").strip() and alg.startswith("HS"):
        raise HTTPException(
            status_code=500,
            detail="Invalid JWT configuration: asymmetric JWT_PUBLIC_KEY cannot use HS* algorithm",
        )
    algorithms = [alg]
    issuer = os.getenv("JWT_ISSUER", "").strip() or None
    audience = os.getenv("JWT_AUDIENCE", "").strip() or None

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=algorithms,
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "sub", "iat"]},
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


def _resolve_api_key(raw_key: str, db: Session) -> OperatorContext:
    """Authenticate a machine-to-machine X-API-Key via SHA-256 hash lookup."""
    hashed = hash_api_key(raw_key)
    key_row = db.scalar(
        select(TenantApiKey).where(
            TenantApiKey.key_hash == hashed,
            TenantApiKey.is_active.is_(True),
        )
    )
    if key_row is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked X-API-Key")

    if key_row.expires_at is not None:
        exp_utc = (
            key_row.expires_at.replace(tzinfo=timezone.utc)
            if key_row.expires_at.tzinfo is None
            else key_row.expires_at.astimezone(timezone.utc)
        )
        if exp_utc <= utc_now():
            raise HTTPException(status_code=401, detail="Expired X-API-Key")

    role_norm = key_row.role.strip().lower()
    if role_norm not in VALID_ROLES:
        raise HTTPException(status_code=403, detail="API key has invalid role configuration")

    return OperatorContext(
        tenant_id=key_row.tenant_id,
        role=role_norm,  # type: ignore[arg-type]
        operator_id=f"apikey:{key_row.key_prefix}",
        auth_scheme="api_key",
    )


def get_operator_context(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_tenant_id: str = Header(default="default_tenant", alias="X-Tenant-ID"),
    x_operator_role: str = Header(default="ops_manager", alias="X-Operator-Role"),
    x_operator_id: str = Header(default="system-operator", alias="X-Operator-ID"),
    db: Session = Depends(get_db),
) -> OperatorContext:
    """Resolve authenticated OperatorContext from Bearer JWT, X-API-Key, or dev headers."""
    if authorization is not None and authorization.strip():
        scheme, _, token = authorization.strip().partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=401,
                detail="Authorization header must use Bearer <token> format",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return decode_bearer_token(token.strip())

    if x_api_key is not None and x_api_key.strip():
        return _resolve_api_key(x_api_key.strip(), db)

    if get_auth_mode() == "jwt":
        raise HTTPException(
            status_code=401,
            detail="Missing Authorization Bearer token or X-API-Key",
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
