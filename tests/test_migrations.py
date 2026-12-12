"""Tests verifying Alembic migrations apply and roll back cleanly."""

from pathlib import Path

from sqlalchemy import inspect

from alembic import command
from alembic.config import Config
from app.db import create_sqlalchemy_engine


def test_alembic_upgrade_and_downgrade_lifecycle(tmp_path: Path) -> None:
    """Alembic upgrade head creates all 5 tables + embedding column, downgrade removes them."""
    db_path = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_path}"

    alembic_cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(alembic_cfg, "head")
    engine = create_sqlalchemy_engine(db_url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {
            "processed_events",
            "quarantined_events",
            "extracted_insights",
            "audit_logs",
            "erp_sync_outbox",
            "tenant_configs",
            "tenant_api_keys",
            "alembic_version",
        }.issubset(tables)
        processed_cols = {col["name"] for col in inspector.get_columns("processed_events")}
        assert "embedding" in processed_cols
        assert "payload_hash" in processed_cols
    finally:
        engine.dispose()

    command.downgrade(alembic_cfg, "base")
    engine_after = create_sqlalchemy_engine(db_url)
    try:
        remaining = set(inspect(engine_after).get_table_names())
        assert "processed_events" not in remaining
        assert "quarantined_events" not in remaining
        assert "extracted_insights" not in remaining
        assert "audit_logs" not in remaining
        assert "erp_sync_outbox" not in remaining
        assert "tenant_configs" not in remaining
        assert "tenant_api_keys" not in remaining
    finally:
        engine_after.dispose()
