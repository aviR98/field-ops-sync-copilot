"""Add pgvector embedding column, Postgres HNSW/GIN indexes, and erp_sync_outbox table.

Revision ID: 0002_pgvector_and_erp_outbox
Revises: 0001_initial_schema
Create Date: 2026-12-12 17:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0002_pgvector_and_erp_outbox"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enable pgvector on Postgres, add embedding column, and create erp_sync_outbox."""
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.add_column(
            "processed_events",
            sa.Column("embedding", Vector(128), nullable=True),
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_processed_events_embedding_hnsw "
            "ON processed_events USING hnsw (embedding vector_cosine_ops)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_processed_events_fts_gin "
            "ON processed_events USING gin "
            "(to_tsvector('english', coalesce(site_code, '') || ' ' || "
            "coalesce(device_id, '') || ' ' || coalesce(raw_notes, '')))"
        )
    else:
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.add_column(sa.Column("embedding", sa.JSON(), nullable=True))

    op.create_table(
        "erp_sync_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("insight_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("target_system", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("erp_payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("external_erp_ref", sa.String(length=128), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["event_id"], ["processed_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["insight_id"], ["extracted_insights.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_erp_sync_outbox_tenant_id", "erp_sync_outbox", ["tenant_id"])
    op.create_index("ix_erp_sync_outbox_insight_id", "erp_sync_outbox", ["insight_id"], unique=True)
    op.create_index("ix_erp_sync_outbox_event_id", "erp_sync_outbox", ["event_id"])
    op.create_index("ix_erp_sync_outbox_status", "erp_sync_outbox", ["status"])


def downgrade() -> None:
    """Drop erp_sync_outbox and embedding column/indexes."""
    op.drop_index("ix_erp_sync_outbox_status", table_name="erp_sync_outbox")
    op.drop_index("ix_erp_sync_outbox_event_id", table_name="erp_sync_outbox")
    op.drop_index("ix_erp_sync_outbox_insight_id", table_name="erp_sync_outbox")
    op.drop_index("ix_erp_sync_outbox_tenant_id", table_name="erp_sync_outbox")
    op.drop_table("erp_sync_outbox")

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_processed_events_fts_gin")
        op.execute("DROP INDEX IF EXISTS ix_processed_events_embedding_hnsw")
        op.drop_column("processed_events", "embedding")
    else:
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.drop_column("embedding")
