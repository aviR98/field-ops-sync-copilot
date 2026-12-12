"""Pydantic v2 API boundary schemas and ORM-to-schema serializers."""

import json
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.models import (
    AuditLog,
    ErpSyncJob,
    ExtractedInsight,
    OperatorUser,
    ProcessedEvent,
    QuarantinedEvent,
    TenantApiKey,
    TenantConfig,
    TenantSchemaDefinition,
    TenantUsage,
)
from app.services.hybrid_search import HybridSearchHit
from app.url_guard import (
    mask_dsn,
    mask_signing_secret,
    validate_safe_postgres_dsn,
    validate_safe_webhook_url,
    validate_sql_identifier,
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_PAYLOAD_DEPTH = 6
_MAX_PAYLOAD_NODES = 200
_MAX_PAYLOAD_BYTES = 32_768


def _measure_json_complexity(obj: Any, depth: int = 0) -> int:
    """Validate nesting depth and total node count for untrusted JSON payloads."""
    if depth > _MAX_PAYLOAD_DEPTH:
        raise ValueError(f"payload exceeds max nesting depth ({_MAX_PAYLOAD_DEPTH})")
    if isinstance(obj, dict):
        count = 1
        for k, v in obj.items():
            if len(str(k)) > 128:
                raise ValueError("payload key exceeds 128 characters")
            count += _measure_json_complexity(v, depth + 1)
            if count > _MAX_PAYLOAD_NODES:
                raise ValueError(f"payload exceeds max complexity ({_MAX_PAYLOAD_NODES} nodes)")
        return count
    if isinstance(obj, list):
        count = 1
        for item in obj:
            count += _measure_json_complexity(item, depth + 1)
            if count > _MAX_PAYLOAD_NODES:
                raise ValueError(f"payload exceeds max complexity ({_MAX_PAYLOAD_NODES} nodes)")
        return count
    return 1


class HealthResponse(BaseModel):
    """Response schema for service health checks."""

    status: Literal["ok"]
    service: str
    timestamp: str


class AuditEvent(BaseModel):
    """Inbound field audit payload submitted by offline-capable mobile clients."""

    idempotency_key: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Client-generated unique key used to deduplicate offline retries.",
    )
    device_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Identifier of the mobile device originating the audit event.",
    )
    site_code: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Target facility or job-site identifier.",
    )
    raw_notes: str = Field(
        default="",
        max_length=16_000,
        description="Unstructured technician notes captured during inspection.",
    )
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary structured telemetry or form fields from the client.",
    )

    @field_validator("idempotency_key", "device_id", "site_code")
    @classmethod
    def _reject_control_chars_and_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        if _CONTROL_CHAR_RE.search(cleaned):
            raise ValueError("Field contains disallowed control characters")
        return cleaned

    @field_validator("payload")
    @classmethod
    def _bound_payload_complexity(cls, value: dict[str, Any]) -> dict[str, Any]:
        _measure_json_complexity(value)
        encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > _MAX_PAYLOAD_BYTES:
            raise ValueError(f"payload exceeds max serialized size ({_MAX_PAYLOAD_BYTES} bytes)")
        return value


class ProcessedEventRecord(BaseModel):
    """Serialized representation of a persisted ProcessedEvent row."""

    id: int
    tenant_id: str
    idempotency_key: str
    device_id: str
    site_code: str
    raw_notes: str
    payload: dict[str, Any]
    payload_hash: str | None = None
    ingested_at: str


class IngestResponse(BaseModel):
    """Response schema for valid or deduplicated event ingestion."""

    status: Literal["ingested", "duplicate_ignored"]
    idempotency_key: str
    received_at: str
    record: ProcessedEventRecord


class QuarantineAcceptedResponse(BaseModel):
    """Response schema when a schema-drifted event is routed to dead-letter quarantine."""

    status: Literal["quarantined"]
    quarantine_id: int
    error_reason: str


class EventsListResponse(BaseModel):
    """Paginated response for processed events."""

    items: list[ProcessedEventRecord]
    total: int
    limit: int
    offset: int


class QuarantinedEventRecord(BaseModel):
    """Serialized representation of a QuarantinedEvent row."""

    id: int
    tenant_id: str
    raw_payload: Any
    error_reason: str
    source_hint: str | None
    status: Literal["quarantined", "replayed"]
    created_at: str
    replayed_at: str | None


class QuarantineListResponse(BaseModel):
    """Paginated response for quarantined dead-letter events."""

    items: list[QuarantinedEventRecord]
    total: int
    limit: int
    offset: int


class ReplayResponse(BaseModel):
    """Response schema after patching and replaying a quarantined event."""

    status: Literal["replayed"]
    quarantine_id: int
    ingest_status: Literal["ingested", "duplicate_ignored"]
    record: ProcessedEventRecord


class ExtractedInsightRecord(BaseModel):
    """Serialized representation of a PII-scrubbed ExtractedInsight row."""

    id: int
    event_id: int
    tenant_id: str
    redacted_notes: str
    pii_redacted_count: int
    structured_data: dict[str, Any]
    confidence_score: float
    review_status: Literal["auto_approved", "needs_review", "approved", "rejected"]
    created_at: str
    reviewed_at: str | None = None


class ReviewQueueResponse(BaseModel):
    """Paginated response for human-in-the-loop extracted insights queue."""

    items: list[ExtractedInsightRecord]
    total: int
    limit: int
    offset: int


class ReviewDecisionRequest(BaseModel):
    """Operator decision payload for approving or rejecting an extracted insight."""

    decision: Literal["approved", "rejected"]
    reviewer_note: str = Field(default="", max_length=500)


class HybridSearchResponse(BaseModel):
    """Response schema for tenant-isolated hybrid retrieval."""

    query: str
    tenant_id: str
    total: int
    hits: list[HybridSearchHit]


class AuditLogRecord(BaseModel):
    """Serialized immutable RBAC audit log record."""

    id: int
    tenant_id: str
    actor_role: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: str
    details: dict[str, Any]
    created_at: str


class AuditLogListResponse(BaseModel):
    """Paginated response for tenant-scoped RBAC audit logs."""

    items: list[AuditLogRecord]
    total: int
    limit: int
    offset: int


class ExportEventsResponse(BaseModel):
    """Tenant-scoped redacted events export payload."""

    tenant_id: str
    exported_count: int
    items: list[ProcessedEventRecord]


class TenantMetricsResponse(BaseModel):
    """Real-time operational telemetry counts for a single tenant."""

    tenant_id: str
    processed_events_total: int
    quarantined_open_total: int
    quarantined_replayed_total: int
    insights_total: int
    insights_needs_review_total: int
    insights_auto_approved_total: int
    insights_approved_total: int
    insights_rejected_total: int
    total_pii_redacted: int
    erp_pending_total: int = 0
    erp_synced_total: int = 0


class ErpSyncJobRecord(BaseModel):
    """Serialized representation of an outbound legacy ERP outbox job."""

    id: int
    tenant_id: str
    insight_id: int
    event_id: int
    target_system: str
    idempotency_key: str
    erp_payload: dict[str, Any]
    status: str
    attempt_count: int
    max_attempts: int
    last_error: str | None = None
    external_erp_ref: str | None = None
    created_at: str
    synced_at: str | None = None


class ErpOutboxListResponse(BaseModel):
    """Paginated response for tenant-scoped ERP outbox jobs."""

    items: list[ErpSyncJobRecord]
    total: int
    limit: int
    offset: int


class DevTokenRequest(BaseModel):
    """Payload to mint a signed HS256 JWT in local dev_headers mode."""

    tenant_id: str = Field(default="default_tenant", min_length=1, max_length=64)
    role: Literal["field_tech", "ops_manager", "admin"] = "ops_manager"
    operator_id: str = Field(default="demo-operator", min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """Bearer access token response."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105


class DemoLoginRequest(BaseModel):
    """Request schema for POST /auth/demo-login."""

    email: str = Field(..., min_length=3, max_length=255)
    tenant_id: str = Field(default="default_tenant", min_length=1, max_length=64)
    role: Literal["field_tech", "ops_manager", "admin"] = "ops_manager"
    demo_passcode: str | None = None


class DemoLoginUser(BaseModel):
    """Authenticated user metadata returned by /auth/demo-login."""

    email: str
    tenant_id: str
    role: Literal["field_tech", "ops_manager", "admin"]


class DemoLoginResponse(BaseModel):
    """JWT login response returned by /auth/demo-login."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int = 3600
    user: DemoLoginUser


class TenantConfigRecord(BaseModel):
    """Serialized per-tenant AI extraction and outbound sink configuration."""

    tenant_id: str
    display_name: str
    auto_approve_confidence: float = Field(ge=0.0, le=1.0)
    financial_escalation_threshold_inr: float = Field(ge=0.0)
    llm_provider: Literal["heuristic", "openai", "ollama"]
    erp_webhook_url: str | None = None
    sink_type: Literal["webhook", "postgres_upsert", "mock"] = "webhook"
    webhook_signing_secret: str = ""
    revealed_webhook_signing_secret: str | None = None
    target_postgres_dsn: str | None = None
    has_target_postgres_dsn: bool = False
    target_table_name: str = "synced_work_orders"
    slack_alert_webhook_url: str | None = None
    monthly_event_quota: int = 10000
    updated_at: str


class TenantConfigUpdate(BaseModel):
    """Payload to update per-tenant extraction thresholds, LLM provider, and sink settings."""

    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    auto_approve_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    financial_escalation_threshold_inr: float = Field(default=50000.0, ge=0.0)
    llm_provider: Literal["heuristic", "openai", "ollama"] = "heuristic"
    erp_webhook_url: str | None = Field(default=None, max_length=512)
    sink_type: Literal["webhook", "postgres_upsert", "mock"] = "webhook"
    target_postgres_dsn: str | None = Field(default=None, max_length=512)
    target_table_name: str = Field(default="synced_work_orders", min_length=1, max_length=64)
    slack_alert_webhook_url: str | None = Field(default=None, max_length=512)
    monthly_event_quota: int = Field(default=10000, ge=100, le=10_000_000)

    @field_validator("erp_webhook_url", "slack_alert_webhook_url")
    @classmethod
    def _validate_webhook_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return validate_safe_webhook_url(value)

    @field_validator("target_table_name")
    @classmethod
    def _validate_table_name(cls, value: str) -> str:
        return validate_sql_identifier(value)

    @field_validator("target_postgres_dsn")
    @classmethod
    def _validate_postgres_dsn(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if "***" in value:
            return value.strip()
        return validate_safe_postgres_dsn(value)


class TenantApiKeyCreateRequest(BaseModel):
    """Payload to mint a scoped machine-to-machine API key."""

    label: str = Field(..., min_length=1, max_length=128)
    role: Literal["field_tech", "ops_manager", "admin"] = "field_tech"
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class TenantApiKeyRecord(BaseModel):
    """Metadata for a stored TenantApiKey (never exposes raw secret or hash)."""

    id: int
    tenant_id: str
    key_prefix: str
    label: str
    role: Literal["field_tech", "ops_manager", "admin"]
    is_active: bool
    expires_at: str | None = None
    created_at: str


class TenantApiKeyCreatedResponse(BaseModel):
    """Response returned once on API key creation, including the raw secret key."""

    api_key: str
    record: TenantApiKeyRecord


def to_utc_iso(dt: datetime) -> str:
    """Normalize naive or aware datetimes to UTC ISO-8601 strings."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def serialize_processed(row: ProcessedEvent) -> ProcessedEventRecord:
    """Convert a ProcessedEvent ORM row to its Pydantic response schema."""
    return ProcessedEventRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        idempotency_key=row.idempotency_key,
        device_id=row.device_id,
        site_code=row.site_code,
        raw_notes=row.raw_notes,
        payload=row.payload,
        payload_hash=row.payload_hash,
        ingested_at=to_utc_iso(row.ingested_at),
    )


def serialize_quarantined(row: QuarantinedEvent) -> QuarantinedEventRecord:
    """Convert a QuarantinedEvent ORM row to its Pydantic response schema."""
    normalized_status: Literal["quarantined", "replayed"] = (
        "replayed" if row.status == "replayed" else "quarantined"
    )
    return QuarantinedEventRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        raw_payload=row.raw_payload,
        error_reason=row.error_reason,
        source_hint=row.source_hint,
        status=normalized_status,
        created_at=to_utc_iso(row.created_at),
        replayed_at=to_utc_iso(row.replayed_at) if row.replayed_at is not None else None,
    )


def serialize_insight(row: ExtractedInsight) -> ExtractedInsightRecord:
    """Convert an ExtractedInsight ORM row to its Pydantic response schema."""
    valid_statuses: tuple[
        Literal["auto_approved", "needs_review", "approved", "rejected"], ...
    ] = ("auto_approved", "needs_review", "approved", "rejected")
    normalized_status: Literal["auto_approved", "needs_review", "approved", "rejected"] = (
        row.review_status if row.review_status in valid_statuses else "needs_review"  # type: ignore[assignment]
    )
    return ExtractedInsightRecord(
        id=row.id,
        event_id=row.event_id,
        tenant_id=row.tenant_id,
        redacted_notes=row.redacted_notes,
        pii_redacted_count=row.pii_redacted_count,
        structured_data=row.structured_data,
        confidence_score=row.confidence_score,
        review_status=normalized_status,
        created_at=to_utc_iso(row.created_at),
        reviewed_at=to_utc_iso(row.reviewed_at) if row.reviewed_at is not None else None,
    )


def serialize_audit_log(row: AuditLog) -> AuditLogRecord:
    """Convert an AuditLog ORM row to its Pydantic response schema."""
    return AuditLogRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        actor_role=row.actor_role,
        actor_id=row.actor_id,
        action=row.action,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        details=row.details,
        created_at=to_utc_iso(row.created_at),
    )


def serialize_erp_job(row: ErpSyncJob) -> ErpSyncJobRecord:
    """Convert an ErpSyncJob ORM row to its Pydantic response schema."""
    return ErpSyncJobRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        insight_id=row.insight_id,
        event_id=row.event_id,
        target_system=row.target_system,
        idempotency_key=row.idempotency_key,
        erp_payload=row.erp_payload,
        status=row.status,
        attempt_count=row.attempt_count,
        max_attempts=row.max_attempts,
        last_error=row.last_error,
        external_erp_ref=row.external_erp_ref,
        created_at=to_utc_iso(row.created_at),
        synced_at=to_utc_iso(row.synced_at) if row.synced_at is not None else None,
    )


def serialize_tenant_config(
    row: TenantConfig,
    *,
    revealed_signing_secret: str | None = None,
) -> TenantConfigRecord:
    """Convert a TenantConfig ORM row to its Pydantic response schema."""
    provider: Literal["heuristic", "openai", "ollama"] = (
        row.llm_provider if row.llm_provider in ("heuristic", "openai", "ollama") else "heuristic"  # type: ignore[assignment]
    )
    sink: Literal["webhook", "postgres_upsert", "mock"] = (
        row.sink_type if row.sink_type in ("webhook", "postgres_upsert", "mock") else "webhook"  # type: ignore[assignment]
    )
    return TenantConfigRecord(
        tenant_id=row.tenant_id,
        display_name=row.display_name,
        auto_approve_confidence=row.auto_approve_confidence,
        financial_escalation_threshold_inr=row.financial_escalation_threshold_inr,
        llm_provider=provider,
        erp_webhook_url=row.erp_webhook_url,
        sink_type=sink,
        webhook_signing_secret=mask_signing_secret(row.webhook_signing_secret),
        revealed_webhook_signing_secret=revealed_signing_secret,
        target_postgres_dsn=mask_dsn(row.target_postgres_dsn),
        has_target_postgres_dsn=bool(row.target_postgres_dsn),
        target_table_name=row.target_table_name,
        slack_alert_webhook_url=row.slack_alert_webhook_url,
        monthly_event_quota=row.monthly_event_quota,
        updated_at=to_utc_iso(row.updated_at),
    )


def serialize_api_key(row: TenantApiKey) -> TenantApiKeyRecord:
    """Convert a TenantApiKey ORM row to its Pydantic response schema."""
    role_val: Literal["field_tech", "ops_manager", "admin"] = (
        row.role if row.role in ("field_tech", "ops_manager", "admin") else "field_tech"  # type: ignore[assignment]
    )
    return TenantApiKeyRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        key_prefix=row.key_prefix,
        label=row.label,
        role=role_val,
        is_active=row.is_active,
        expires_at=to_utc_iso(row.expires_at) if row.expires_at is not None else None,
        created_at=to_utc_iso(row.created_at),
    )


class BulkHealRequest(BaseModel):
    """Rule-based bulk patch specification for quarantined payloads."""

    field_renames: dict[str, str] = Field(default_factory=dict)
    default_values: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=500, ge=1, le=2000)


class BulkHealResponse(BaseModel):
    """Summary returned by POST /quarantine/bulk-heal."""

    matched: int
    replayed: int
    still_quarantined: int


class BatchIngestSummary(BaseModel):
    """Summary returned by POST /ingest/batch across JSON, JSONL, or CSV rows."""

    total: int
    ingested: int
    duplicate_ignored: int
    conflicts: int
    quarantined: int


class UserLoginRequest(BaseModel):
    """Credentials for password-backed operator login via POST /auth/login."""

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=256)
    tenant_id: str = Field(default="default_tenant", min_length=1, max_length=64)


class RevokeTokenRequest(BaseModel):
    """Admin request to revoke an active JWT by its jti claim."""

    jti: str = Field(..., min_length=4, max_length=64)
    expires_at: datetime | None = None


class LogoutResponse(BaseModel):
    """Response returned after revoking the active JWT on logout/revocation."""

    status: Literal["revoked"]
    jti: str | None = None


class OperatorUserCreateRequest(BaseModel):
    """Admin payload to provision a tenant-scoped operator account."""

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=10, max_length=256)
    role: Literal["field_tech", "ops_manager", "admin"] = "ops_manager"


class OperatorUserRecord(BaseModel):
    """Public metadata for an OperatorUser (never exposes password_hash)."""

    id: int
    tenant_id: str
    email: str
    role: Literal["field_tech", "ops_manager", "admin"]
    is_active: bool
    created_at: str


def serialize_operator_user(row: OperatorUser) -> OperatorUserRecord:
    """Convert an OperatorUser ORM row to its Pydantic response schema."""
    role_val: Literal["field_tech", "ops_manager", "admin"] = (
        row.role if row.role in ("field_tech", "ops_manager", "admin") else "field_tech"  # type: ignore[assignment]
    )
    return OperatorUserRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        email=row.email,
        role=role_val,
        is_active=row.is_active,
        created_at=to_utc_iso(row.created_at),
    )


class TenantSchemaTemplateInfo(BaseModel):
    """Metadata describing a built-in vertical schema template."""

    template_key: str
    name: str
    description: str
    json_schema: dict[str, Any]


class TenantSchemaDefinitionRecord(BaseModel):
    """Active or saved schema definition for a tenant."""

    id: int | None = None
    tenant_id: str
    template_key: str
    name: str
    description: str
    json_schema: dict[str, Any]
    is_active: bool = True
    updated_at: str


class TenantSchemaUpdateRequest(BaseModel):
    """Request payload to activate a vertical template or save a custom schema."""

    template_key: str = Field(..., min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    json_schema: dict[str, Any] | None = None

    @field_validator("json_schema")
    @classmethod
    def _validate_custom_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _measure_json_complexity(value)
        return value


class TenantSchemasResponse(BaseModel):
    """Response returned by GET /tenant/schemas and PUT /tenant/schemas."""

    active_schema: TenantSchemaDefinitionRecord
    available_templates: list[TenantSchemaTemplateInfo]


def serialize_tenant_schema(row: TenantSchemaDefinition) -> TenantSchemaDefinitionRecord:
    """Convert a TenantSchemaDefinition ORM row to its Pydantic response schema."""
    return TenantSchemaDefinitionRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        template_key=row.template_key,
        name=row.name,
        description=row.description,
        json_schema=row.json_schema,
        is_active=row.is_active,
        updated_at=to_utc_iso(row.updated_at),
    )


class TenantUsageResponse(BaseModel):
    """Monthly tenant consumption vs plan quota."""

    tenant_id: str
    billing_month: str
    events_ingested: int
    events_quarantined: int
    ai_extractions: int
    erp_dispatches: int
    monthly_event_quota: int
    utilization_pct: float
    updated_at: str


class TestAlertResponse(BaseModel):
    """Response returned by POST /tenant/test-alert."""

    delivered: bool
    detail: str


def serialize_tenant_usage(row: TenantUsage, monthly_quota: int) -> TenantUsageResponse:
    """Convert a TenantUsage ORM row and quota into a TenantUsageResponse."""
    safe_quota = max(1, monthly_quota)
    utilization = round((row.events_ingested / safe_quota) * 100.0, 2)
    return TenantUsageResponse(
        tenant_id=row.tenant_id,
        billing_month=row.billing_month,
        events_ingested=row.events_ingested,
        events_quarantined=row.events_quarantined,
        ai_extractions=row.ai_extractions,
        erp_dispatches=row.erp_dispatches,
        monthly_event_quota=monthly_quota,
        utilization_pct=utilization,
        updated_at=to_utc_iso(row.updated_at),
    )
