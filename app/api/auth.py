"""Authentication endpoints: password login, JWT logout/revocation, and gated demo login."""

import hmac
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.logging_config import logger
from app.models import OperatorUser, utc_now
from app.schemas import (
    DemoLoginRequest,
    DemoLoginResponse,
    DemoLoginUser,
    DevTokenRequest,
    LogoutResponse,
    RevokeTokenRequest,
    TokenResponse,
    UserLoginRequest,
)
from app.security import (
    OperatorContext,
    create_access_token,
    get_auth_mode,
    get_operator_context,
    rate_limit,
    record_audit_log,
    require_roles,
    revoke_token_jti,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["security"])

_auth_rate_limit = Depends(rate_limit("auth", "RATE_LIMIT_AUTH_PER_MIN", 20))


@router.post(
    "/login",
    response_model=DemoLoginResponse,
    dependencies=[_auth_rate_limit],
)
def password_login(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
) -> DemoLoginResponse:
    """Authenticate an OperatorUser with PBKDF2 password verification and mint a JWT."""
    email = payload.email.strip().lower()
    tenant_id = payload.tenant_id.strip()
    user = db.scalar(
        select(OperatorUser).where(
            OperatorUser.tenant_id == tenant_id,
            OperatorUser.email == email,
        )
    )
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        logger.warning(
            "Failed operator password login attempt",
            extra={"event_data": {"tenant_id": tenant_id, "email": email}},
        )
        raise HTTPException(
            status_code=401,
            detail="Invalid operator credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    role_val = user.role if user.role in ("field_tech", "ops_manager", "admin") else "field_tech"
    token = create_access_token(
        tenant_id=user.tenant_id,
        role=role_val,  # type: ignore[arg-type]
        operator_id=user.email,
        expires_minutes=60,
    )
    ctx = OperatorContext(
        tenant_id=user.tenant_id,
        role=role_val,  # type: ignore[arg-type]
        operator_id=user.email,
        auth_scheme="jwt",
    )
    record_audit_log(
        db=db,
        context=ctx,
        action="user_login",
        resource_type="operator_users",
        resource_id=user.id,
        details={"email": user.email},
    )
    db.commit()
    return DemoLoginResponse(
        access_token=token,
        token_type="bearer",  # noqa: S106
        expires_in=3600,
        user=DemoLoginUser(email=user.email, tenant_id=user.tenant_id, role=role_val),  # type: ignore[arg-type]
    )


@router.post("/logout", response_model=LogoutResponse)
def logout_session(
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> LogoutResponse:
    """Revoke the caller's current JWT jti immediately and append an RBAC audit log."""
    if context.jti:
        exp_dt = (
            datetime.fromtimestamp(context.token_exp, tz=timezone.utc)
            if context.token_exp
            else utc_now() + timedelta(hours=1)
        )
        revoke_token_jti(
            db,
            jti=context.jti,
            tenant_id=context.tenant_id,
            expires_at=exp_dt,
            revoked_by=context.operator_id,
        )
        record_audit_log(
            db=db,
            context=context,
            action="user_logout",
            resource_type="revoked_tokens",
            resource_id=context.jti,
            details={"operator_id": context.operator_id},
        )
        db.commit()
    return LogoutResponse(status="revoked", jti=context.jti)


@router.post("/revoke", response_model=LogoutResponse)
def admin_revoke_token(
    payload: RevokeTokenRequest,
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> LogoutResponse:
    """Allow a tenant admin to revoke any JWT jti immediately."""
    exp_dt = payload.expires_at or (utc_now() + timedelta(hours=24))
    revoke_token_jti(
        db,
        jti=payload.jti.strip(),
        tenant_id=context.tenant_id,
        expires_at=exp_dt,
        revoked_by=context.operator_id,
    )
    record_audit_log(
        db=db,
        context=context,
        action="token_revoked",
        resource_type="revoked_tokens",
        resource_id=payload.jti.strip(),
        details={"revoked_by": context.operator_id},
    )
    db.commit()
    return LogoutResponse(status="revoked", jti=payload.jti.strip())


@router.post(
    "/demo-login",
    response_model=DemoLoginResponse,
    dependencies=[_auth_rate_limit],
)
def demo_login(payload: DemoLoginRequest) -> DemoLoginResponse:
    """Issue a signed HS256 JWT for Demo Login Gate when explicitly enabled and authorized."""
    auth_mode = get_auth_mode()
    demo_enabled = os.getenv("ENABLE_DEMO_LOGIN", "").strip().lower() == "true"
    configured_passcode = os.getenv("DEMO_PASSCODE", "").strip()

    if auth_mode == "jwt":
        if not demo_enabled:
            raise HTTPException(
                status_code=403,
                detail="Demo login is disabled in strict JWT mode (set ENABLE_DEMO_LOGIN=true).",
            )
        if not configured_passcode:
            raise HTTPException(
                status_code=403,
                detail="DEMO_PASSCODE must be configured when ENABLE_DEMO_LOGIN=true in JWT mode.",
            )

    if configured_passcode and not hmac.compare_digest(
        payload.demo_passcode or "",
        configured_passcode,
    ):
        logger.warning(
            "Rejected demo login attempt due to invalid passcode",
            extra={"event_data": {"tenant_id": payload.tenant_id.strip(), "role": payload.role}},
        )
        raise HTTPException(status_code=401, detail="Invalid demo passcode")

    email = payload.email.strip()
    tenant_id = payload.tenant_id.strip()
    token = create_access_token(
        tenant_id=tenant_id,
        role=payload.role,
        operator_id=email,
        expires_minutes=60,
    )
    logger.info(
        "Demo workspace JWT issued",
        extra={
            "event_data": {
                "tenant_id": tenant_id,
                "role": payload.role,
                "auth_mode": auth_mode,
            }
        },
    )
    return DemoLoginResponse(
        access_token=token,
        token_type="bearer",  # noqa: S106
        expires_in=3600,
        user=DemoLoginUser(email=email, tenant_id=tenant_id, role=payload.role),
    )


@router.post(
    "/token",
    response_model=TokenResponse,
    dependencies=[_auth_rate_limit],
)
def issue_dev_token(payload: DevTokenRequest) -> TokenResponse:
    """Mint an HS256 Bearer JWT in local dev_headers mode for testing/UI demos."""
    if get_auth_mode() == "jwt":
        raise HTTPException(
            status_code=403,
            detail=(
                "Dev token minting is disabled when AUTH_MODE=jwt. "
                "Use /auth/demo-login or OIDC."
            ),
        )
    token = create_access_token(
        tenant_id=payload.tenant_id,
        role=payload.role,
        operator_id=payload.operator_id,
        expires_minutes=60,
    )
    return TokenResponse(access_token=token)
