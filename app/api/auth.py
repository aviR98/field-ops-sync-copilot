"""Authentication endpoints: demo workspace login and dev token issuer."""

import os

from fastapi import APIRouter, HTTPException

from app.schemas import (
    DemoLoginRequest,
    DemoLoginResponse,
    DemoLoginUser,
    DevTokenRequest,
    TokenResponse,
)
from app.security import create_access_token, get_auth_mode

router = APIRouter(prefix="/auth", tags=["security"])


@router.post("/demo-login", response_model=DemoLoginResponse)
def demo_login(payload: DemoLoginRequest) -> DemoLoginResponse:
    """Issue a signed HS256 JWT for interactive Demo Login Gate & OIDC-compatible flows."""
    configured_passcode = os.getenv("DEMO_PASSCODE", "").strip()
    if configured_passcode and payload.demo_passcode != configured_passcode:
        raise HTTPException(status_code=401, detail="Invalid demo passcode")

    email = payload.email.strip()
    tenant_id = payload.tenant_id.strip()
    token = create_access_token(
        tenant_id=tenant_id,
        role=payload.role,
        operator_id=email,
        expires_minutes=1440,
    )
    return DemoLoginResponse(
        access_token=token,
        token_type="bearer",
        expires_in=86400,
        user=DemoLoginUser(email=email, tenant_id=tenant_id, role=payload.role),
    )


@router.post("/token", response_model=TokenResponse)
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
    )
    return TokenResponse(access_token=token)
