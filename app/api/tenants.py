"""Self-serve tenant extraction rules, BYOM LLM routing, and scoped API key endpoints."""

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import OperatorUser, TenantApiKey, TenantConfig, utc_now
from app.schemas import (
    OperatorUserCreateRequest,
    OperatorUserRecord,
    TenantApiKeyCreatedResponse,
    TenantApiKeyCreateRequest,
    TenantApiKeyRecord,
    TenantConfigRecord,
    TenantConfigUpdate,
    TenantSchemasResponse,
    TenantSchemaTemplateInfo,
    TenantSchemaUpdateRequest,
    serialize_api_key,
    serialize_operator_user,
    serialize_tenant_config,
    serialize_tenant_schema,
)
from app.security import (
    OperatorContext,
    get_operator_context,
    hash_api_key,
    hash_password,
    record_audit_log,
    require_roles,
)
from app.services.schema_templates import (
    VERTICAL_TEMPLATES,
    activate_tenant_schema,
    get_active_schema_definition,
)

router = APIRouter(prefix="/tenant", tags=["tenant"])
MAX_ACTIVE_API_KEYS_PER_TENANT = 25


def get_or_default_tenant_config(db: Session, tenant_id: str) -> TenantConfig:
    """Fetch persisted TenantConfig or return an unsaved default configuration."""
    row = db.get(TenantConfig, tenant_id)
    if row is not None:
        return row
    return TenantConfig(
        tenant_id=tenant_id,
        display_name=tenant_id,
        auto_approve_confidence=0.85,
        financial_escalation_threshold_inr=50000.0,
        llm_provider="heuristic",
        erp_webhook_url=None,
        updated_at=utc_now(),
    )


@router.get("/config", response_model=TenantConfigRecord)
def read_tenant_config(
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> TenantConfigRecord:
    """Return active AI thresholds, LLM provider, and ERP webhook settings for the tenant."""
    return serialize_tenant_config(get_or_default_tenant_config(db, context.tenant_id))


@router.put("/config", response_model=TenantConfigRecord)
def update_tenant_config(
    payload: TenantConfigUpdate,
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> TenantConfigRecord:
    """Upsert per-tenant extraction thresholds, LLM provider, and ERP webhook settings."""
    row = db.get(TenantConfig, context.tenant_id)
    if row is None:
        row = TenantConfig(
            tenant_id=context.tenant_id,
            display_name=payload.display_name or context.tenant_id,
            auto_approve_confidence=payload.auto_approve_confidence,
            financial_escalation_threshold_inr=payload.financial_escalation_threshold_inr,
            llm_provider=payload.llm_provider,
            erp_webhook_url=payload.erp_webhook_url,
            updated_at=utc_now(),
        )
        db.add(row)
    else:
        if payload.display_name is not None:
            row.display_name = payload.display_name
        row.auto_approve_confidence = payload.auto_approve_confidence
        row.financial_escalation_threshold_inr = payload.financial_escalation_threshold_inr
        row.llm_provider = payload.llm_provider
        row.erp_webhook_url = payload.erp_webhook_url
        row.updated_at = utc_now()

    record_audit_log(
        db=db,
        context=context,
        action="tenant_config_update",
        resource_type="tenant_configs",
        resource_id=context.tenant_id,
        details={
            "auto_approve_confidence": row.auto_approve_confidence,
            "financial_escalation_threshold_inr": row.financial_escalation_threshold_inr,
            "llm_provider": row.llm_provider,
        },
    )
    db.commit()
    db.refresh(row)
    return serialize_tenant_config(row)


@router.get("/api-keys", response_model=list[TenantApiKeyRecord])
def list_tenant_api_keys(
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[TenantApiKeyRecord]:
    """List scoped machine-to-machine API keys for the active tenant."""
    rows = db.scalars(
        select(TenantApiKey)
        .where(TenantApiKey.tenant_id == context.tenant_id)
        .order_by(TenantApiKey.created_at.desc(), TenantApiKey.id.desc())
    ).all()
    return [serialize_api_key(row) for row in rows]


@router.post("/api-keys", response_model=TenantApiKeyCreatedResponse)
def create_tenant_api_key(
    payload: TenantApiKeyCreateRequest,
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> TenantApiKeyCreatedResponse:
    """Create a scoped fops_live_* API key and return its plaintext value once."""
    active_count = int(
        db.scalar(
            select(func.count(TenantApiKey.id)).where(
                TenantApiKey.tenant_id == context.tenant_id,
                TenantApiKey.is_active.is_(True),
            )
        )
        or 0
    )
    if active_count >= MAX_ACTIVE_API_KEYS_PER_TENANT:
        raise HTTPException(
            status_code=409,
            detail=f"Tenant reached maximum active API keys ({MAX_ACTIVE_API_KEYS_PER_TENANT})",
        )

    raw_key = f"fops_live_{secrets.token_urlsafe(24)}"
    expires_at = (
        utc_now() + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days is not None
        else None
    )
    row = TenantApiKey(
        tenant_id=context.tenant_id,
        key_prefix=raw_key[:16],
        key_hash=hash_api_key(raw_key),
        label=payload.label.strip(),
        role=payload.role,
        is_active=True,
        expires_at=expires_at,
        created_at=utc_now(),
    )
    db.add(row)
    db.flush()

    record_audit_log(
        db=db,
        context=context,
        action="api_key_created",
        resource_type="tenant_api_keys",
        resource_id=row.id,
        details={"label": row.label, "role": row.role, "key_prefix": row.key_prefix},
    )
    db.commit()
    db.refresh(row)
    return TenantApiKeyCreatedResponse(api_key=raw_key, record=serialize_api_key(row))


@router.delete("/api-keys/{key_id}", response_model=TenantApiKeyRecord)
def revoke_tenant_api_key(
    key_id: int,
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> TenantApiKeyRecord:
    """Revoke an existing API key belonging to the caller's tenant."""
    row = db.scalar(
        select(TenantApiKey).where(
            TenantApiKey.id == key_id,
            TenantApiKey.tenant_id == context.tenant_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail=f"API key {key_id} not found")

    row.is_active = False
    record_audit_log(
        db=db,
        context=context,
        action="api_key_revoked",
        resource_type="tenant_api_keys",
        resource_id=row.id,
        details={"key_prefix": row.key_prefix},
    )
    db.commit()
    db.refresh(row)
    return serialize_api_key(row)


@router.get("/users", response_model=list[OperatorUserRecord])
def list_tenant_users(
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[OperatorUserRecord]:
    """List operator accounts registered under the caller's tenant."""
    rows = db.scalars(
        select(OperatorUser)
        .where(OperatorUser.tenant_id == context.tenant_id)
        .order_by(OperatorUser.id.desc())
    ).all()
    return [serialize_operator_user(row) for row in rows]


@router.post("/users", response_model=OperatorUserRecord)
def create_tenant_user(
    payload: OperatorUserCreateRequest,
    context: OperatorContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> OperatorUserRecord:
    """Provision a password-authenticated OperatorUser inside the caller's tenant."""
    email = payload.email.strip().lower()
    existing = db.scalar(
        select(OperatorUser).where(
            OperatorUser.tenant_id == context.tenant_id,
            OperatorUser.email == email,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Operator '{email}' already exists in tenant")

    row = OperatorUser(
        tenant_id=context.tenant_id,
        email=email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
        created_at=utc_now(),
    )
    db.add(row)
    db.flush()

    record_audit_log(
        db=db,
        context=context,
        action="user_created",
        resource_type="operator_users",
        resource_id=row.id,
        details={"email": row.email, "role": row.role},
    )
    db.commit()
    db.refresh(row)
    return serialize_operator_user(row)


def _available_template_infos() -> list[TenantSchemaTemplateInfo]:
    return [
        TenantSchemaTemplateInfo(
            template_key=spec.template_key,
            name=spec.name,
            description=spec.description,
            json_schema=spec.json_schema,
        )
        for spec in VERTICAL_TEMPLATES.values()
    ]


@router.get("/schemas", response_model=TenantSchemasResponse)
def get_tenant_schemas(
    context: OperatorContext = Depends(get_operator_context),
    db: Session = Depends(get_db),
) -> TenantSchemasResponse:
    """Return the active vertical/custom extraction schema and available templates."""
    active = get_active_schema_definition(db, context.tenant_id)
    return TenantSchemasResponse(
        active_schema=serialize_tenant_schema(active),
        available_templates=_available_template_infos(),
    )


@router.put("/schemas", response_model=TenantSchemasResponse)
def update_tenant_schema(
    payload: TenantSchemaUpdateRequest,
    context: OperatorContext = Depends(require_roles("ops_manager", "admin")),
    db: Session = Depends(get_db),
) -> TenantSchemasResponse:
    """Activate a built-in vertical template or upsert a custom JSON schema definition."""
    row = activate_tenant_schema(
        db=db,
        tenant_id=context.tenant_id,
        template_key=payload.template_key,
        name=payload.name,
        description=payload.description,
        json_schema=payload.json_schema,
    )
    record_audit_log(
        db=db,
        context=context,
        action="tenant_schema_update",
        resource_type="tenant_schema_definitions",
        resource_id=row.template_key,
        details={"template_key": row.template_key, "name": row.name},
    )
    db.commit()
    db.refresh(row)
    return TenantSchemasResponse(
        active_schema=serialize_tenant_schema(row),
        available_templates=_available_template_infos(),
    )
