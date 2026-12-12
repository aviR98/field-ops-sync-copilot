"""SQLAlchemy ORM models for ingestion, quarantine, extraction, audit logs, and ERP outbox."""

import secrets
from datetime import datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.db import Base


def utc_now() -> datetime:
    """Return a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class EmbeddingVector(TypeDecorator[list[float]]):
    """Dialect-aware 128-dim vector: pgvector Vector(128) on Postgres, JSON on SQLite."""

    impl = JSON
    cache_ok = True
    comparator_factory = Vector.comparator_factory

    def __init__(self, dim: int = 128) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        """Use native pgvector type on PostgreSQL and JSON everywhere else."""
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> Any:
        """Serialize vector elements as plain Python floats."""
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        """Normalize pgvector ndarray or JSON list back into list[float]."""
        if value is None:
            return None
        return [float(x) for x in value]


class ProcessedEvent(Base):
    """Durable record of a validated, deduplicated field-ops audit event."""

    __tablename__ = "processed_events"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_processed_events_tenant_idem_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="default_tenant",
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False,
    )
    device_id: Mapped[str] = mapped_column(String(255), nullable=False)
    site_code: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    raw_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(128), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class QuarantinedEvent(Base):
    """Dead-letter record for schema-drifted or malformed legacy ERP payloads."""

    __tablename__ = "quarantined_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="default_tenant",
        index=True,
    )
    raw_payload: Mapped[Any] = mapped_column(JSON, nullable=False)
    error_reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_hint: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="quarantined",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    replayed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class ExtractedInsight(Base):
    """PII-scrubbed, grounded AI extraction linked to a durable ProcessedEvent."""

    __tablename__ = "extracted_insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("processed_events.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="default_tenant",
        index=True,
    )
    redacted_notes: Mapped[str] = mapped_column(Text, nullable=False)
    pii_redacted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    structured_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="auto_approved",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class AuditLog(Base):
    """Immutable RBAC audit trail for sensitive operator actions."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class ErpSyncJob(Base):
    """Transactional outbox record for outbound legacy ERP work-order synchronization."""

    __tablename__ = "erp_sync_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    insight_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("extracted_insights.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("processed_events.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    target_system: Mapped[str] = mapped_column(String(64), nullable=False, default="legacy_erp")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    erp_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_erp_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def _default_webhook_secret() -> str:
    """Generate a random per-tenant HMAC-SHA256 webhook signing secret."""
    return f"whsec_{secrets.token_hex(24)}"


class TenantConfig(Base):
    """Per-tenant AI extraction thresholds, provider routing, and outbound sink settings."""

    __tablename__ = "tenant_configs"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    auto_approve_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.85)
    financial_escalation_threshold_inr: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=50000.0,
    )
    llm_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="heuristic")
    erp_webhook_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sink_type: Mapped[str] = mapped_column(String(32), nullable=False, default="webhook")
    webhook_signing_secret: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default=_default_webhook_secret,
    )
    target_postgres_dsn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    target_table_name: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="synced_work_orders",
    )
    slack_alert_webhook_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    monthly_event_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=10000)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class TenantApiKey(Base):
    """Scoped machine-to-machine API key hashed with SHA-256 for mobile/ERP ingestion."""

    __tablename__ = "tenant_api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="field_tech")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class RevokedToken(Base):
    """Server-side JWT jti revocation blocklist supporting immediate logout/revocation."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    revoked_by: Mapped[str] = mapped_column(String(128), nullable=False)


class OperatorUser(Base):
    """Per-tenant operator account with PBKDF2-HMAC-SHA256 salted password hash."""

    __tablename__ = "operator_users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_operator_users_tenant_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="ops_manager")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class DistributedCircuitState(Base):
    """Shared circuit-breaker state per tenant for multi-worker ERP dispatch."""

    __tablename__ = "distributed_circuit_states"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opened_at_epoch: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class DistributedRateLimitBucket(Base):
    """Shared sliding-window counter fallback when Redis is not configured."""

    __tablename__ = "distributed_rate_limits"

    bucket_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    window_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class TenantSchemaDefinition(Base):
    """Per-tenant active vertical or custom JSON Schema definition for AI extraction."""

    __tablename__ = "tenant_schema_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "template_key", name="uq_tenant_schemas_tenant_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    template_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    json_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class TenantUsage(Base):
    """Monthly tenant usage counters for billing quota metering."""

    __tablename__ = "tenant_usage"
    __table_args__ = (
        UniqueConstraint("tenant_id", "billing_month", name="uq_tenant_usage_tenant_month"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    billing_month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    events_ingested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_quarantined: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_extractions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    erp_dispatches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
