"""Initial schema: processed_events, quarantined_events, extracted_insights, audit_logs.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-12 16:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create core tables and indexes for ingestion, quarantine, extraction, and audit logs."""
    op.create_table(
        "processed_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("device_id", sa.String(length=255), nullable=False),
        sa.Column("site_code", sa.String(length=64), nullable=False),
        sa.Column("raw_notes", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_processed_events_tenant_id", "processed_events", ["tenant_id"])
    op.create_index(
        "ix_processed_events_idempotency_key",
        "processed_events",
        ["idempotency_key"],
        unique=True,
    )
    op.create_index("ix_processed_events_site_code", "processed_events", ["site_code"])

    op.create_table(
        "quarantined_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("raw_payload", sa.JSON(), nullable=False),
        sa.Column("error_reason", sa.Text(), nullable=False),
        sa.Column("source_hint", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("replayed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_quarantined_events_tenant_id", "quarantined_events", ["tenant_id"])
    op.create_index("ix_quarantined_events_status", "quarantined_events", ["status"])

    op.create_table(
        "extracted_insights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("redacted_notes", sa.Text(), nullable=False),
        sa.Column("pii_redacted_count", sa.Integer(), nullable=False),
        sa.Column("structured_data", sa.JSON(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["event_id"], ["processed_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_extracted_insights_event_id",
        "extracted_insights",
        ["event_id"],
        unique=True,
    )
    op.create_index("ix_extracted_insights_tenant_id", "extracted_insights", ["tenant_id"])
    op.create_index("ix_extracted_insights_review_status", "extracted_insights", ["review_status"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_tenant_id", "audit_logs", ["tenant_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])


def downgrade() -> None:
    """Drop all application tables and indexes."""
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_index("ix_audit_logs_tenant_id", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("ix_extracted_insights_review_status", table_name="extracted_insights")
    op.drop_index("ix_extracted_insights_tenant_id", table_name="extracted_insights")
    op.drop_index("ix_extracted_insights_event_id", table_name="extracted_insights")
    op.drop_table("extracted_insights")

    op.drop_index("ix_quarantined_events_status", table_name="quarantined_events")
    op.drop_index("ix_quarantined_events_tenant_id", table_name="quarantined_events")
    op.drop_table("quarantined_events")

    op.drop_index("ix_processed_events_site_code", table_name="processed_events")
    op.drop_index("ix_processed_events_idempotency_key", table_name="processed_events")
    op.drop_index("ix_processed_events_tenant_id", table_name="processed_events")
    op.drop_table("processed_events")
