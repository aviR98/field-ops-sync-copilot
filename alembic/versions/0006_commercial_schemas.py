"""Add tenant_schema_definitions table and PostgreSQL tenant RLS policy.

Revision ID: 0006_commercial_schemas
Revises: 0005_enterprise_security
Create Date: 2026-12-12 18:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_commercial_schemas"
down_revision: str | None = "0005_enterprise_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create tenant_schema_definitions table and enable Postgres RLS."""
    op.create_table(
        "tenant_schema_definitions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("template_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("json_schema", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "template_key", name="uq_tenant_schemas_tenant_key"),
    )
    op.create_index(
        "ix_tenant_schema_definitions_tenant_id",
        "tenant_schema_definitions",
        ["tenant_id"],
    )
    op.create_index(
        "ix_tenant_schema_definitions_template_key",
        "tenant_schema_definitions",
        ["template_key"],
    )
    op.create_index(
        "ix_tenant_schema_definitions_is_active",
        "tenant_schema_definitions",
        ["is_active"],
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE tenant_schema_definitions ENABLE ROW LEVEL SECURITY")
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_schema_definitions")
        op.execute(
            "CREATE POLICY tenant_isolation ON tenant_schema_definitions "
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
    """Drop tenant_schema_definitions table and indexes."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_schema_definitions")
        op.execute("ALTER TABLE tenant_schema_definitions DISABLE ROW LEVEL SECURITY")

    op.drop_index(
        "ix_tenant_schema_definitions_is_active",
        table_name="tenant_schema_definitions",
    )
    op.drop_index(
        "ix_tenant_schema_definitions_template_key",
        table_name="tenant_schema_definitions",
    )
    op.drop_index(
        "ix_tenant_schema_definitions_tenant_id",
        table_name="tenant_schema_definitions",
    )
    op.drop_table("tenant_schema_definitions")
