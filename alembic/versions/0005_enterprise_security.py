"""Add JWT revocation, operator users, distributed state tables, and Postgres RLS.

Revision ID: 0005_enterprise_security
Revises: 0004_security_hardening
Create Date: 2026-12-12 18:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_enterprise_security"
down_revision: str | None = "0004_security_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RLS_TABLES: tuple[str, ...] = (
    "processed_events",
    "quarantined_events",
    "extracted_insights",
    "audit_logs",
    "erp_sync_outbox",
    "tenant_configs",
)


def upgrade() -> None:
    """Create security/distributed state tables and enable PostgreSQL tenant RLS policies."""
    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_by", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index("ix_revoked_tokens_tenant_id", "revoked_tokens", ["tenant_id"])

    op.create_table(
        "operator_users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "email", name="uq_operator_users_tenant_email"),
    )
    op.create_index("ix_operator_users_tenant_id", "operator_users", ["tenant_id"])
    op.create_index("ix_operator_users_email", "operator_users", ["email"])

    op.create_table(
        "distributed_circuit_states",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("opened_at_epoch", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )

    op.create_table(
        "distributed_rate_limits",
        sa.Column("bucket_key", sa.String(length=180), nullable=False),
        sa.Column("window_epoch", sa.Integer(), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("bucket_key"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in _RLS_TABLES:
            op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")  # noqa: S608
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
            op.execute(
                f"CREATE POLICY tenant_isolation ON {table_name} "  # noqa: S608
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
    """Drop PostgreSQL RLS policies and enterprise security tables."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in _RLS_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table_name}")
            op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")

    op.drop_table("distributed_rate_limits")
    op.drop_table("distributed_circuit_states")
    op.drop_index("ix_operator_users_email", table_name="operator_users")
    op.drop_index("ix_operator_users_tenant_id", table_name="operator_users")
    op.drop_table("operator_users")
    op.drop_index("ix_revoked_tokens_tenant_id", table_name="revoked_tokens")
    op.drop_table("revoked_tokens")
