"""Authentication endpoints: gated demo workspace login and dev token issuer."""

import hmac
import os

from fastapi import APIRouter, Depends, HTTPException

from app.logging_config import logger
from app.schemas import (
    DemoLoginRequest,
    DemoLoginResponse,
    DemoLoginUser,
    DevTokenRequest,
    TokenResponse,
)
from app.security import create_access_token, get_auth_mode, rate_limit

router = APIRouter(prefix="/auth", tags=["security"])

_auth_rate_limit = Depends(rate_limit("auth", "RATE_LIMIT_AUTH_PER_MIN", 20))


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
