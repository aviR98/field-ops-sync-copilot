"""Database engine, session lifecycle, and dependency injection helpers."""

import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

load_dotenv()

DEFAULT_DATABASE_URL = "sqlite:///./field_ops.db"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def get_database_url() -> str:
    """Resolve the database connection string from environment configuration."""
    configured = os.getenv("DATABASE_URL", "").strip()
    if configured:
        return configured
    env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if env in ("prod", "production", "staging"):
        raise RuntimeError("DATABASE_URL must be explicitly set in staging/production")
    return DEFAULT_DATABASE_URL


def create_sqlalchemy_engine(database_url: str | None = None) -> Engine:
    """Create a configured SQLAlchemy Engine for PostgreSQL or SQLite."""
    resolved_url = database_url or get_database_url()
    if resolved_url.startswith("sqlite"):
        kwargs: dict[str, object] = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in resolved_url:
            kwargs["poolclass"] = StaticPool
        return create_engine(resolved_url, **kwargs)
    return create_engine(resolved_url, pool_pre_ping=True)


engine = create_sqlalchemy_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(bind_engine: Engine | None = None) -> None:
    """Register ORM models, enable pgvector on Postgres, and create/upgrade tables."""
    import app.models  # noqa: F401

    target_engine = bind_engine or engine
    if target_engine.dialect.name == "postgresql":
        with target_engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

    Base.metadata.create_all(bind=target_engine)

    # Ensure pre-existing local SQLite/Postgres databases gain additive columns safely.
    inspector = inspect(target_engine)
    tenant_alter_ddl = {
        "processed_events": (
            "ALTER TABLE processed_events "
            "ADD COLUMN tenant_id VARCHAR(64) NOT NULL DEFAULT 'default_tenant'"
        ),
        "quarantined_events": (
            "ALTER TABLE quarantined_events "
            "ADD COLUMN tenant_id VARCHAR(64) NOT NULL DEFAULT 'default_tenant'"
        ),
    }
    for table_name, ddl_sql in tenant_alter_ddl.items():
        if inspector.has_table(table_name):
            cols = {col["name"] for col in inspector.get_columns(table_name)}
            if "tenant_id" not in cols:
                with target_engine.begin() as conn:
                    conn.execute(text(ddl_sql))
    if inspector.has_table("processed_events"):
        p_cols = {col["name"] for col in inspector.get_columns("processed_events")}
        if "embedding" not in p_cols:
            emb_sql = (
                "ALTER TABLE processed_events ADD COLUMN embedding VECTOR(128)"
                if target_engine.dialect.name == "postgresql"
                else "ALTER TABLE processed_events ADD COLUMN embedding JSON"
            )
            with target_engine.begin() as conn:
                conn.execute(text(emb_sql))
        if "payload_hash" not in p_cols:
            with target_engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE processed_events ADD COLUMN payload_hash VARCHAR(64)")
                )
    if inspector.has_table("tenant_api_keys"):
        k_cols = {col["name"] for col in inspector.get_columns("tenant_api_keys")}
        if "expires_at" not in k_cols:
            exp_sql = (
                "ALTER TABLE tenant_api_keys ADD COLUMN expires_at TIMESTAMPTZ"
                if target_engine.dialect.name == "postgresql"
                else "ALTER TABLE tenant_api_keys ADD COLUMN expires_at DATETIME"
            )
            with target_engine.begin() as conn:
                conn.execute(text(exp_sql))
    if inspector.has_table("tenant_configs"):
        tc_cols = {col["name"] for col in inspector.get_columns("tenant_configs")}
        tc_additions = {
            "sink_type": (
                "ALTER TABLE tenant_configs ADD COLUMN sink_type VARCHAR(32) "
                "NOT NULL DEFAULT 'webhook'"
            ),
            "webhook_signing_secret": (
                "ALTER TABLE tenant_configs ADD COLUMN webhook_signing_secret VARCHAR(128) "
                "NOT NULL DEFAULT 'whsec_local_dev'"
            ),
            "target_postgres_dsn": (
                "ALTER TABLE tenant_configs ADD COLUMN target_postgres_dsn VARCHAR(512)"
            ),
            "target_table_name": (
                "ALTER TABLE tenant_configs ADD COLUMN target_table_name VARCHAR(64) "
                "NOT NULL DEFAULT 'synced_work_orders'"
            ),
            "slack_alert_webhook_url": (
                "ALTER TABLE tenant_configs ADD COLUMN slack_alert_webhook_url VARCHAR(512)"
            ),
            "monthly_event_quota": (
                "ALTER TABLE tenant_configs ADD COLUMN monthly_event_quota INTEGER "
                "NOT NULL DEFAULT 10000"
            ),
        }
        for col_name, ddl in tc_additions.items():
            if col_name not in tc_cols:
                with target_engine.begin() as conn:
                    conn.execute(text(ddl))


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session and ensure cleanup after request completion."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
