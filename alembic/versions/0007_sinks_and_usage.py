"""Add sink config columns on tenant_configs and create tenant_usage metering table.

Revision ID: 0007_sinks_and_usage
Revises: 0006_commercial_schemas
Create Date: 2026-12-12 18:50:00.000000
"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_sinks_and_usage"
down_revision: str | None = "0006_commercial_schemas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Extend tenant_configs with sink/alert/quota columns and add tenant_usage table."""
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    new_cols = [
        sa.Column("sink_type", sa.String(length=32), nullable=False, server_default="webhook"),
        sa.Column(
            "webhook_signing_secret",
            sa.String(length=128),
            nullable=True,
        ),
        sa.Column("target_postgres_dsn", sa.String(length=512), nullable=True),
        sa.Column(
            "target_table_name",
            sa.String(length=64),
            nullable=False,
            server_default="synced_work_orders",
        ),
        sa.Column("slack_alert_webhook_url", sa.String(length=512), nullable=True),
        sa.Column(
            "monthly_event_quota",
            sa.Integer(),
            nullable=False,
            server_default="10000",
        ),
    ]

    if is_postgres:
        for col in new_cols:
            op.add_column("tenant_configs", col)
    else:
        with op.batch_alter_table("tenant_configs") as batch_op:
            for col in new_cols:
                batch_op.add_column(col)

    # Backfill unique per-tenant secrets instead of using a predictable static default.
    existing_tenants = bind.execute(
        sa.text("SELECT tenant_id FROM tenant_configs WHERE webhook_signing_secret IS NULL")
    ).fetchall()
    for (tenant_id_val,) in existing_tenants:
        bind.execute(
            sa.text(
                "UPDATE tenant_configs SET webhook_signing_secret = :secret "
                "WHERE tenant_id = :tenant_id"
            ),
            {"secret": f"whsec_{secrets.token_hex(24)}", "tenant_id": tenant_id_val},
        )

    if is_postgres:
        op.alter_column(
            "tenant_configs",
            "webhook_signing_secret",
            existing_type=sa.String(length=128),
            nullable=False,
        )
    else:
        with op.batch_alter_table("tenant_configs") as batch_op:
            batch_op.alter_column(
                "webhook_signing_secret",
                existing_type=sa.String(length=128),
                nullable=False,
            )

    op.create_table(
        "tenant_usage",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("billing_month", sa.String(length=7), nullable=False),
        sa.Column("events_ingested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("events_quarantined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ai_extractions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("erp_dispatches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "billing_month", name="uq_tenant_usage_tenant_month"),
    )
    op.create_index("ix_tenant_usage_tenant_id", "tenant_usage", ["tenant_id"])
    op.create_index("ix_tenant_usage_billing_month", "tenant_usage", ["billing_month"])

    if is_postgres:
        op.execute("ALTER TABLE tenant_usage ENABLE ROW LEVEL SECURITY")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_usage")
        op.execute(
            "CREATE POLICY tenant_isolation ON tenant_usage "
            "USING ("
            "coalesce(current_setting('app.current_tenant', true), '') = '' "
            "OR tenant_id = current_setting('app.current_tenant', true)"
            ") "
            "WITH CHECK ("
            "coalesce(current_setting('app.current_tenant', true), '') = '' "
            "OR tenant_id = current_setting('app.current_tenant', true)"
            ")"
        )


def downgrade() -> None:
    """Drop tenant_usage table and remove sink/quota columns from tenant_configs."""
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_usage")
        op.execute("ALTER TABLE tenant_usage DISABLE ROW LEVEL SECURITY")

    op.drop_index("ix_tenant_usage_billing_month", table_name="tenant_usage")
    op.drop_index("ix_tenant_usage_tenant_id", table_name="tenant_usage")
    op.drop_table("tenant_usage")

    drop_names = (
        "monthly_event_quota",
        "slack_alert_webhook_url",
        "target_table_name",
        "target_postgres_dsn",
        "webhook_signing_secret",
        "sink_type",
    )
    if is_postgres:
        for name in drop_names:
            op.drop_column("tenant_configs", name)
    else:
        with op.batch_alter_table("tenant_configs") as batch_op:
            for name in drop_names:
                batch_op.drop_column(name)
