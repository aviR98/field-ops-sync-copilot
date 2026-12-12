"""Tenant-scoped idempotency_key uniqueness and API key expiration support.

Revision ID: 0004_security_hardening
Revises: 0003_tenant_config_and_payload_hash
Create Date: 2026-12-12 18:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_security_hardening"
down_revision: str | None = "0003_tenant_config_and_payload_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Scope processed_events idempotency_key per tenant and add tenant_api_keys.expires_at."""
    op.drop_index("ix_processed_events_idempotency_key", table_name="processed_events")
    op.create_index(
        "ix_processed_events_idempotency_key",
        "processed_events",
        ["idempotency_key"],
        unique=False,
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.create_unique_constraint(
            "uq_processed_events_tenant_idem_key",
            "processed_events",
            ["tenant_id", "idempotency_key"],
        )
        op.add_column(
            "tenant_api_keys",
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        )
    else:
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.create_unique_constraint(
                "uq_processed_events_tenant_idem_key",
                ["tenant_id", "idempotency_key"],
            )
        with op.batch_alter_table("tenant_api_keys") as batch_op:
            batch_op.add_column(
                sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
            )


def downgrade() -> None:
    """Revert tenant-scoped idempotency constraint and tenant_api_keys.expires_at."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_column("tenant_api_keys", "expires_at")
        op.drop_constraint(
            "uq_processed_events_tenant_idem_key",
            "processed_events",
            type_="unique",
        )
    else:
        with op.batch_alter_table("tenant_api_keys") as batch_op:
            batch_op.drop_column("expires_at")
        with op.batch_alter_table("processed_events") as batch_op:
            batch_op.drop_constraint("uq_processed_events_tenant_idem_key", type_="unique")

    op.drop_index("ix_processed_events_idempotency_key", table_name="processed_events")
    op.create_index(
        "ix_processed_events_idempotency_key",
        "processed_events",
        ["idempotency_key"],
        unique=True,
    )
