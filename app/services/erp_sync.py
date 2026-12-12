"""Transactional outbox and circuit-breaker dispatcher for legacy ERP sync."""

import hashlib
import hmac
import json
import os
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Engine, Float, MetaData, String, Table, Text, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.db import create_sqlalchemy_engine
from app.logging_config import logger
from app.models import ErpSyncJob, ExtractedInsight, ProcessedEvent, TenantConfig, utc_now
from app.services.distributed_state import load_distributed_circuit, save_distributed_circuit
from app.services.usage import record_tenant_usage
from app.url_guard import (
    validate_safe_postgres_dsn,
    validate_safe_webhook_url,
    validate_sql_identifier,
)

CircuitState = Literal["closed", "open", "half_open"]
_CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "@", "\t", "\r")
_MAX_SINK_ENGINES = 8
_sink_engine_cache: OrderedDict[str, Engine] = OrderedDict()
_sink_engine_lock = threading.Lock()


def _get_pooled_sink_engine(dsn: str) -> tuple[Engine, bool]:
    """Return a cached Engine for Postgres sinks or an ephemeral one for SQLite sinks."""
    if dsn.startswith("sqlite"):
        return create_sqlalchemy_engine(dsn), True
    with _sink_engine_lock:
        cached = _sink_engine_cache.get(dsn)
        if cached is not None:
            _sink_engine_cache.move_to_end(dsn)
            return cached, False
        engine = create_sqlalchemy_engine(dsn)
        _sink_engine_cache[dsn] = engine
        if len(_sink_engine_cache) > _MAX_SINK_ENGINES:
            _, evicted = _sink_engine_cache.popitem(last=False)
            evicted.dispose()
        return engine, False


def _neutralize_formula_str(value: Any) -> Any:
    """Prevent CSV/spreadsheet formula injection in strings exported to downstream ERPs."""
    if isinstance(value, str):
        if value.startswith(_CSV_FORMULA_PREFIXES):
            return f"'{value}"
        return value
    if isinstance(value, list):
        return [_neutralize_formula_str(item) for item in value]
    if isinstance(value, dict):
        return {k: _neutralize_formula_str(v) for k, v in value.items()}
    return value


class CircuitBreaker:
    """In-process circuit breaker protecting downstream legacy ERPs from retry storms."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.consecutive_failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> CircuitState:
        """Compute current circuit breaker state."""
        if self.opened_at is None:
            return "closed"
        elapsed = time.monotonic() - self.opened_at
        if elapsed >= self.recovery_timeout_seconds:
            return "half_open"
        return "open"

    def allow_request(self) -> bool:
        """Return True if downstream ERP calls are currently permitted."""
        return self.state in ("closed", "half_open")

    def record_success(self) -> None:
        """Reset failure counters after a successful ERP delivery."""
        self.consecutive_failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        """Increment failure count and trip breaker open upon reaching threshold."""
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.opened_at = time.monotonic()

    def reset(self) -> None:
        """Reset circuit breaker state (for tests and manual recovery)."""
        self.consecutive_failures = 0
        self.opened_at = None


class TenantCircuitBreakerManager:
    """Thread-safe registry providing isolated CircuitBreaker state per tenant."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self._lock = threading.Lock()
        self._breakers: dict[str, CircuitBreaker] = {}

    def for_tenant(self, tenant_id: str) -> CircuitBreaker:
        """Return or initialize the CircuitBreaker dedicated to tenant_id."""
        with self._lock:
            breaker = self._breakers.get(tenant_id)
            if breaker is None:
                breaker = CircuitBreaker(
                    failure_threshold=self.failure_threshold,
                    recovery_timeout_seconds=self.recovery_timeout_seconds,
                )
                self._breakers[tenant_id] = breaker
            return breaker

    @property
    def state(self) -> CircuitState:
        """Return default_tenant circuit state for backward-compatible callers."""
        return self.for_tenant("default_tenant").state

    @property
    def consecutive_failures(self) -> int:
        """Return default_tenant failure count for backward-compatible callers."""
        return self.for_tenant("default_tenant").consecutive_failures

    def allow_request(self) -> bool:
        """Check default_tenant breaker state."""
        return self.for_tenant("default_tenant").allow_request()

    def record_success(self) -> None:
        """Record success on default_tenant breaker."""
        self.for_tenant("default_tenant").record_success()

    def record_failure(self) -> None:
        """Record failure on default_tenant breaker."""
        self.for_tenant("default_tenant").record_failure()

    def reset(self) -> None:
        """Reset all tenant circuit breakers (for tests and manual recovery)."""
        with self._lock:
            for breaker in self._breakers.values():
                breaker.reset()
            self._breakers.clear()


erp_circuit_breaker = TenantCircuitBreakerManager()


class ErpDispatchSummary(BaseModel):
    """Summary returned after flushing pending/retryable ERP outbox jobs."""

    processed: int
    synced: int
    retried: int
    failed: int
    skipped_circuit_open: int
    circuit_state: CircuitState


def build_erp_work_order_payload(
    event: ProcessedEvent,
    insight: ExtractedInsight,
) -> dict[str, Any]:
    """Transform an approved ExtractedInsight into an ERP-ready work-order payload."""
    data = insight.structured_data
    return {
        "erp_idempotency_key": event.idempotency_key,
        "tenant_id": insight.tenant_id,
        "site_code": _neutralize_formula_str(event.site_code),
        "device_id": _neutralize_formula_str(event.device_id),
        "incident_category": data.get("incident_category"),
        "urgency": data.get("urgency"),
        "sku_codes": _neutralize_formula_str(data.get("sku_codes", [])),
        "estimated_financial_impact_inr": data.get("estimated_financial_impact_inr"),
        "recommended_action": _neutralize_formula_str(data.get("recommended_action")),
        "redacted_notes": _neutralize_formula_str(insight.redacted_notes),
        "confidence_score": insight.confidence_score,
        "review_status": insight.review_status,
    }


def enqueue_erp_sync(
    db: Session,
    event: ProcessedEvent,
    insight: ExtractedInsight,
    target_system: str = "legacy_erp",
) -> ErpSyncJob:
    """Idempotently enqueue an approved/auto_approved insight into erp_sync_outbox."""
    existing = db.scalar(select(ErpSyncJob).where(ErpSyncJob.insight_id == insight.id))
    if existing is not None:
        return existing

    job = ErpSyncJob(
        tenant_id=insight.tenant_id,
        insight_id=insight.id,
        event_id=event.id,
        target_system=target_system,
        idempotency_key=f"erp-{event.tenant_id}-{event.idempotency_key}",
        erp_payload=build_erp_work_order_payload(event, insight),
        status="pending",
        attempt_count=0,
        max_attempts=3,
        created_at=utc_now(),
    )
    db.add(job)
    return job


def _deliver_postgres_upsert(job: ErpSyncJob, tenant_cfg: TenantConfig | None) -> str:
    """Idempotently upsert a verified ERP work order into a buyer's PostgreSQL/SQLite table."""
    raw_dsn = (
        (tenant_cfg.target_postgres_dsn if tenant_cfg else None)
        or os.getenv("ERP_TARGET_POSTGRES_DSN", "")
    ).strip()
    if not raw_dsn:
        raise RuntimeError("target_postgres_dsn must be configured for postgres_upsert sink")

    safe_dsn = validate_safe_postgres_dsn(raw_dsn)
    table_name = validate_sql_identifier(
        tenant_cfg.target_table_name if tenant_cfg else "synced_work_orders"
    )
    payload = job.erp_payload
    sku_codes_val = payload.get("sku_codes")
    sku_text = (
        ",".join(str(x) for x in sku_codes_val)
        if isinstance(sku_codes_val, list)
        else str(sku_codes_val or "")
    )
    synced_ts = utc_now()
    target_engine, dispose_after = _get_pooled_sink_engine(safe_dsn)
    try:
        meta = MetaData()
        sink_table = Table(
            table_name,
            meta,
            Column("idempotency_key", String(255), primary_key=True),
            Column("tenant_id", String(64), nullable=False),
            Column("site_code", String(64), nullable=False),
            Column("device_id", String(255), nullable=False),
            Column("incident_category", String(64)),
            Column("urgency", String(32)),
            Column("sku_codes", Text),
            Column("estimated_financial_impact_inr", Float),
            Column("recommended_action", Text),
            Column("redacted_notes", Text),
            Column("confidence_score", Float),
            Column("review_status", String(32)),
            Column("payload_json", Text, nullable=False),
            Column("synced_at", DateTime(timezone=True)),
        )
        row_values = {
            "idempotency_key": job.idempotency_key,
            "tenant_id": job.tenant_id,
            "site_code": str(payload.get("site_code") or ""),
            "device_id": str(payload.get("device_id") or ""),
            "incident_category": str(payload.get("incident_category") or ""),
            "urgency": str(payload.get("urgency") or ""),
            "sku_codes": sku_text,
            "estimated_financial_impact_inr": payload.get("estimated_financial_impact_inr"),
            "recommended_action": str(payload.get("recommended_action") or ""),
            "redacted_notes": str(payload.get("redacted_notes") or ""),
            "confidence_score": payload.get("confidence_score"),
            "review_status": str(payload.get("review_status") or ""),
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "synced_at": synced_ts,
        }
        with target_engine.begin() as conn:
            sink_table.create(bind=conn, checkfirst=True)
            insert_fn = (
                pg_insert if target_engine.dialect.name == "postgresql" else sqlite_insert
            )
            stmt = insert_fn(sink_table).values(**row_values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["idempotency_key"],
                set_={
                    "incident_category": stmt.excluded.incident_category,
                    "urgency": stmt.excluded.urgency,
                    "sku_codes": stmt.excluded.sku_codes,
                    "estimated_financial_impact_inr": (
                        stmt.excluded.estimated_financial_impact_inr
                    ),
                    "recommended_action": stmt.excluded.recommended_action,
                    "redacted_notes": stmt.excluded.redacted_notes,
                    "confidence_score": stmt.excluded.confidence_score,
                    "review_status": stmt.excluded.review_status,
                    "payload_json": stmt.excluded.payload_json,
                    "synced_at": stmt.excluded.synced_at,
                },
            )
            conn.execute(stmt)
    finally:
        if dispose_after:
            target_engine.dispose()

    return f"PG-{table_name}-{job.idempotency_key}"


def _deliver_to_erp(
    job: ErpSyncJob,
    tenant_webhook_url: str | None = None,
    tenant_cfg: TenantConfig | None = None,
) -> str:
    """Deliver payload to configured sink (HMAC webhook, Postgres upsert, or local mock)."""
    sink_type = (tenant_cfg.sink_type if tenant_cfg is not None else "webhook").strip().lower()
    if sink_type == "postgres_upsert":
        return _deliver_postgres_upsert(job, tenant_cfg)

    raw_url = (
        tenant_webhook_url
        or (tenant_cfg.erp_webhook_url if tenant_cfg is not None else None)
        or os.getenv("ERP_WEBHOOK_URL", "")
    ).strip()
    if sink_type != "mock" and raw_url:
        safe_url = validate_safe_webhook_url(raw_url)
        body_bytes = json.dumps(
            job.erp_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": job.idempotency_key,
        }
        tenant_secret = (
            tenant_cfg.webhook_signing_secret if tenant_cfg is not None else ""
        ).strip()
        if tenant_secret.startswith("whsec_alembic_"):
            tenant_secret = ""
        signing_secret = tenant_secret or os.getenv("ERP_WEBHOOK_SIGNING_SECRET", "").strip()
        if signing_secret:
            sig = hmac.new(signing_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            headers["X-FieldOps-Signature"] = f"sha256={sig}"
            headers["X-Webhook-Signature"] = f"sha256={sig}"

        response = httpx.post(
            safe_url,
            content=body_bytes,
            headers=headers,
            follow_redirects=False,
            timeout=10.0,
        )
        response.raise_for_status()
        body = response.json() if response.content else {}
        return str(body.get("erp_ref") or f"ERP-WO-{job.id:06d}")

    adapter_mode = os.getenv("ERP_ADAPTER_MODE", "local_mock").strip().lower()
    if adapter_mode == "simulate_outage":
        raise RuntimeError("Simulated legacy ERP 503 Service Unavailable")

    return f"ERP-WO-{job.tenant_id[:6].upper()}-{job.id:06d}"


def _as_utc(dt: datetime) -> datetime:
    """Ensure SQLite naive datetimes compare cleanly against UTC now."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def dispatch_pending_erp_syncs(
    db: Session,
    tenant_id: str,
    limit: int = 50,
    ignore_backoff: bool = False,
    time_budget_seconds: float | None = None,
) -> ErpDispatchSummary:
    """Flush pending and due retryable outbox jobs for a tenant via the circuit breaker."""
    now = utc_now()
    budget = (
        time_budget_seconds
        if time_budget_seconds is not None
        else float(os.getenv("ERP_DISPATCH_TIME_BUDGET_SECS", "15.0"))
    )
    started_monotonic = time.monotonic()
    jobs = db.scalars(
        select(ErpSyncJob)
        .where(
            ErpSyncJob.tenant_id == tenant_id,
            ErpSyncJob.status.in_(("pending", "retry_scheduled")),
        )
        .order_by(ErpSyncJob.id.asc())
        .limit(limit)
    ).all()

    synced = 0
    retried = 0
    failed = 0
    skipped = 0
    processed = 0

    tenant_cfg = db.get(TenantConfig, tenant_id)
    tenant_webhook_url = tenant_cfg.erp_webhook_url if tenant_cfg is not None else None
    breaker = erp_circuit_breaker.for_tenant(tenant_id)
    shared_state = load_distributed_circuit(tenant_id, db=db)
    if shared_state is not None:
        breaker.consecutive_failures, breaker.opened_at = shared_state

    for job in jobs:
        if (time.monotonic() - started_monotonic) >= budget:
            break
        if (
            not ignore_backoff
            and job.next_retry_at is not None
            and _as_utc(job.next_retry_at) > now
        ):
            continue

        if not breaker.allow_request():
            skipped += 1
            continue

        processed += 1
        job.attempt_count += 1
        try:
            erp_ref = _deliver_to_erp(
                job,
                tenant_webhook_url=tenant_webhook_url,
                tenant_cfg=tenant_cfg,
            )
            job.status = "synced"
            job.external_erp_ref = erp_ref
            job.last_error = None
            job.next_retry_at = None
            job.synced_at = utc_now()
            breaker.record_success()
            synced += 1
        except Exception as exc:
            breaker.record_failure()
            job.last_error = str(exc)
            if job.attempt_count >= job.max_attempts:
                job.status = "failed"
                job.next_retry_at = None
                failed += 1
            else:
                backoff_secs = 2**job.attempt_count
                job.status = "retry_scheduled"
                job.next_retry_at = now + timedelta(seconds=backoff_secs)
                retried += 1

    if synced > 0:
        record_tenant_usage(db, tenant_id, erp_dispatches=synced)
    save_distributed_circuit(
        tenant_id,
        breaker.consecutive_failures,
        breaker.opened_at,
        db=db,
    )
    db.commit()
    logger.info(
        "ERP outbox dispatch completed",
        extra={
            "event_data": {
                "tenant_id": tenant_id,
                "processed": processed,
                "synced": synced,
                "retried": retried,
                "failed": failed,
                "skipped_circuit_open": skipped,
                "circuit_state": breaker.state,
            }
        },
    )
    return ErpDispatchSummary(
        processed=processed,
        synced=synced,
        retried=retried,
        failed=failed,
        skipped_circuit_open=skipped,
        circuit_state=breaker.state,
    )
