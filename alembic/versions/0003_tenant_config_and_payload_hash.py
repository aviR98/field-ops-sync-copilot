"""Add payload_hash to processed_events plus tenant_configs and tenant_api_keys tables.

Revision ID: 0003_tenant_config_and_payload_hash
Revises: 0002_pgvector_and_erp_outbox
Create Date: 2026-12-12 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_tenant_config_and_payload_hash"
down_revision: str | None = "0002_pgvector_and_erp_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add payload_hash column and create tenant_configs + tenant_api_keys tables."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.add_column(
            "processed_events",
            sa.Column("payload_hash", sa.String(length=64), nullable=True),
        )
    else:
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.add_column(sa.Column("payload_hash", sa.String(length=64), nullable=True))

    op.create_table(
        "tenant_configs",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("auto_approve_confidence", sa.Float(), nullable=False),
        sa.Column("financial_escalation_threshold_inr", sa.Float(), nullable=False),
        sa.Column("llm_provider", sa.String(length=32), nullable=False),
        sa.Column("erp_webhook_url", sa.String(length=512), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )

    op.create_table(
        "tenant_api_keys",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("key_prefix", sa.String(length=24), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tenant_api_keys_tenant_id", "tenant_api_keys", ["tenant_id"])
    op.create_index("ix_tenant_api_keys_key_hash", "tenant_api_keys", ["key_hash"], unique=True)


def downgrade() -> None:
    """Drop tenant_api_keys, tenant_configs, and processed_events.payload_hash."""
    op.drop_index("ix_tenant_api_keys_key_hash", table_name="tenant_api_keys")
    op.drop_index("ix_tenant_api_keys_tenant_id", table_name="tenant_api_keys")
    op.drop_table("tenant_api_keys")
    op.drop_table("tenant_configs")

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_column("processed_events", "payload_hash")
    else:
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.drop_column("payload_hash")
