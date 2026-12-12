"""Development-only JWT token issuer endpoint (disabled when AUTH_MODE=jwt)."""

from fastapi import APIRouter, HTTPException

from app.schemas import DevTokenRequest, TokenResponse
from app.security import create_access_token, get_auth_mode

router = APIRouter(prefix="/auth", tags=["security"])


@router.post("/token", response_model=TokenResponse)
def issue_dev_token(payload: DevTokenRequest) -> TokenResponse:
    """Mint an HS256 Bearer JWT in local dev_headers mode for testing/UI demos."""
    if get_auth_mode() == "jwt":
        raise HTTPException(
            status_code=403,
            detail="Dev token minting is disabled when AUTH_MODE=jwt. Use your OIDC IdP.",
        )
    token = create_access_token(
        tenant_id=payload.tenant_id,
        role=payload.role,
        operator_id=payload.operator_id,
    )
    return TokenResponse(access_token=token)
