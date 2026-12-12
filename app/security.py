"""Multi-tenant JWT, scoped API-key auth, RBAC enforcement, and immutable audit logging."""

import hashlib
import hmac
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
from jwt import InvalidTokenError, PyJWKClient
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, RevokedToken, TenantApiKey, utc_now
from app.services.distributed_state import distributed_rate_limit_hit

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
_jwk_clients: dict[str, PyJWKClient] = {}
_revoked_jti_cache: set[str] = set()
_PBKDF2_ITERATIONS = 600_000


def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    """Return a cached PyJWKClient instance for OIDC asymmetric key discovery."""
    client = _jwk_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url, cache_keys=True)
        _jwk_clients[jwks_url] = client
    return client


def rate_limit(scope: str, env_var: str, default_per_minute: int) -> Callable[..., None]:
    """Build a FastAPI dependency enforcing distributed or per-IP sliding-window rate limits."""

    def _dependency(request: Request, db: Session = Depends(get_db)) -> None:
        if os.getenv("RATE_LIMIT_DISABLED", "").strip().lower() == "true":
            return
        raw_limit = os.getenv(env_var, "").strip()
        try:
            limit = int(raw_limit) if raw_limit else default_per_minute
        except ValueError:
            limit = default_per_minute
        client_host = request.client.host if request.client else "unknown"
        bucket_key = f"{scope}:{client_host}"
        dist_count = distributed_rate_limit_hit(bucket_key, window_seconds=60, db=db)
        if dist_count is not None:
            if limit > 0 and dist_count > limit:
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Retry shortly.",
                    headers={"Retry-After": "60"},
                )
            return
        rate_limiter.check(bucket_key, max_requests=limit, window_seconds=60)

    return _dependency


class OperatorContext(BaseModel):
    """Authenticated tenant and role context derived from JWT, API key, or dev headers."""

    tenant_id: str = Field(..., min_length=1, max_length=64)
    role: OperatorRole
    operator_id: str = Field(..., min_length=1, max_length=128)
    auth_scheme: Literal["jwt", "api_key", "dev_headers", "oidc"] = "dev_headers"
    jti: str | None = None
    token_exp: int | None = None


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


def hash_password(raw_password: str) -> str:
    """Derive a salted PBKDF2-HMAC-SHA256 password hash string."""
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        raw_password.encode("utf-8"),
        salt.encode("ascii"),
        _PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${derived}"


def verify_password(raw_password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
    except ValueError:
        return False
    salt, expected_hex = parts[2], parts[3]
    actual_hex = hashlib.pbkdf2_hmac(
        "sha256",
        raw_password.encode("utf-8"),
        salt.encode("ascii"),
        iterations,
    ).hex()
    return hmac.compare_digest(actual_hex, expected_hex)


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


def decode_bearer_token(token: str, db: Session | None = None) -> OperatorContext:
    """Cryptographically verify a Bearer JWT or OIDC token and check jti revocation."""
    jwks_url = os.getenv("OIDC_JWKS_URL", "").strip()
    issuer = os.getenv("JWT_ISSUER", "").strip() or None
    audience = os.getenv("JWT_AUDIENCE", "").strip() or None
    auth_scheme: Literal["jwt", "oidc"] = "jwt"

    if jwks_url:
        if not jwks_url.startswith("https://") and (
            os.getenv("ALLOW_INSECURE_OIDC_URL", "").strip().lower() != "true"
        ):
            raise HTTPException(status_code=500, detail="OIDC_JWKS_URL must use https://")
        try:
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token).key
            alg = (os.getenv("OIDC_ALGORITHM", "RS256").strip() or "RS256").upper()
            if alg not in ("RS256", "RS384", "RS512", "ES256", "ES384"):
                raise HTTPException(status_code=500, detail="Unsupported OIDC_ALGORITHM")
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=[alg],
                issuer=issuer,
                audience=audience,
                options={"require": ["exp", "sub"]},
            )
            auth_scheme = "oidc"
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=401,
                detail=f"Invalid or expired OIDC token: {exc}",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
    else:
        key = _resolve_jwt_key(for_signing=False)
        alg = (os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256").upper()
        if alg not in _ALLOWED_JWT_ALGORITHMS:
            raise HTTPException(status_code=500, detail="Unsupported JWT_ALGORITHM configuration")
        if os.getenv("JWT_PUBLIC_KEY", "").strip() and alg.startswith("HS"):
            raise HTTPException(
                status_code=500,
                detail=(
                    "Invalid JWT configuration: asymmetric JWT_PUBLIC_KEY "
                    "cannot use HS* algorithm"
                ),
            )
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[alg],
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

    jti = str(claims.get("jti", "")).strip() or None
    if jti is not None:
        if jti in _revoked_jti_cache:
            raise HTTPException(
                status_code=401,
                detail="Bearer token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if db is not None and db.get(RevokedToken, jti) is not None:
            _revoked_jti_cache.add(jti)
            raise HTTPException(
                status_code=401,
                detail="Bearer token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

    tenant_claim = os.getenv("OIDC_TENANT_CLAIM", "tenant_id").strip() or "tenant_id"
    role_claim = os.getenv("OIDC_ROLE_CLAIM", "role").strip() or "role"
    tenant = str(claims.get(tenant_claim, "")).strip()
    role_raw = str(claims.get(role_claim, "")).strip().lower()
    operator_id = str(claims.get("sub", "")).strip()
    exp_claim = claims.get("exp")
    token_exp = int(exp_claim) if isinstance(exp_claim, (int, float)) else None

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
        auth_scheme=auth_scheme,
        jti=jti,
        token_exp=token_exp,
    )


def revoke_token_jti(
    db: Session,
    *,
    jti: str,
    tenant_id: str,
    expires_at: datetime,
    revoked_by: str,
) -> None:
    """Persist a revoked JWT jti in both DB and process cache."""
    _revoked_jti_cache.add(jti)
    if db.get(RevokedToken, jti) is None:
        db.add(
            RevokedToken(
                jti=jti,
                tenant_id=tenant_id,
                expires_at=expires_at,
                revoked_at=utc_now(),
                revoked_by=revoked_by,
            )
        )


def reset_security_caches() -> None:
    """Clear in-memory rate-limit and revoked-jti caches (for tests)."""
    rate_limiter.reset()
    _revoked_jti_cache.clear()


def _bind_postgres_tenant_rls(db: Session, tenant_id: str) -> None:
    """Set transaction-local Postgres RLS GUC app.current_tenant when running on Postgres."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT set_config('app.current_tenant', :tid, true)"), {"tid": tenant_id})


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
        ctx = decode_bearer_token(token.strip(), db=db)
        _bind_postgres_tenant_rls(db, ctx.tenant_id)
        return ctx

    if x_api_key is not None and x_api_key.strip():
        ctx = _resolve_api_key(x_api_key.strip(), db)
        _bind_postgres_tenant_rls(db, ctx.tenant_id)
        return ctx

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
    ctx = OperatorContext(
        tenant_id=tenant,
        role=role_normalized,  # type: ignore[arg-type]
        operator_id=operator,
        auth_scheme="dev_headers",
    )
    _bind_postgres_tenant_rls(db, ctx.tenant_id)
    return ctx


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
