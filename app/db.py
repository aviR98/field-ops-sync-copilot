"""Database engine, session lifecycle, and dependency injection helpers."""

import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

load_dotenv()

DEFAULT_DATABASE_URL = "postgresql+psycopg://fde_user:fde_pass@localhost:5432/field_ops"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def get_database_url() -> str:
    """Resolve the database connection string from environment configuration."""
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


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
    for table_name in ("processed_events", "quarantined_events"):
        if inspector.has_table(table_name):
            cols = {col["name"] for col in inspector.get_columns(table_name)}
            if "tenant_id" not in cols:
                with target_engine.begin() as conn:
                    conn.execute(
                        text(
                            f"ALTER TABLE {table_name} "
                            "ADD COLUMN tenant_id VARCHAR(64) NOT NULL DEFAULT 'default_tenant'"
                        )
                    )
    if inspector.has_table("processed_events"):
        p_cols = {col["name"] for col in inspector.get_columns("processed_events")}
        if "embedding" not in p_cols:
            col_type = "VECTOR(128)" if target_engine.dialect.name == "postgresql" else "JSON"
            with target_engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE processed_events ADD COLUMN embedding {col_type}"))
        if "payload_hash" not in p_cols:
            with target_engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE processed_events ADD COLUMN payload_hash VARCHAR(64)")
                )


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session and ensure cleanup after request completion."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
