"""Tests verifying Alembic migrations apply and roll back cleanly."""

from pathlib import Path

from sqlalchemy import inspect

from alembic import command
from alembic.config import Config
from app.db import create_sqlalchemy_engine


def test_alembic_upgrade_and_downgrade_lifecycle(tmp_path: Path) -> None:
    """Alembic upgrade head creates all 4 tables and downgrade base removes them."""
    db_path = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_path}"

    alembic_cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(alembic_cfg, "head")
    engine = create_sqlalchemy_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {
            "processed_events",
            "quarantined_events",
            "extracted_insights",
            "audit_logs",
            "alembic_version",
        }.issubset(tables)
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
    finally:
        engine_after.dispose()
