"""Transactional outbox and circuit-breaker dispatcher for legacy ERP sync."""

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.logging_config import logger
from app.models import ErpSyncJob, ExtractedInsight, ProcessedEvent, TenantConfig, utc_now

CircuitState = Literal["closed", "open", "half_open"]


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


erp_circuit_breaker = CircuitBreaker()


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
        "site_code": event.site_code,
        "device_id": event.device_id,
        "incident_category": data.get("incident_category"),
        "urgency": data.get("urgency"),
        "sku_codes": data.get("sku_codes", []),
        "estimated_financial_impact_inr": data.get("estimated_financial_impact_inr"),
        "recommended_action": data.get("recommended_action"),
        "redacted_notes": insight.redacted_notes,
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
        idempotency_key=f"erp-{event.idempotency_key}",
        erp_payload=build_erp_work_order_payload(event, insight),
        status="pending",
        attempt_count=0,
        max_attempts=3,
        created_at=utc_now(),
    )
    db.add(job)
    return job


def _deliver_to_erp(job: ErpSyncJob, tenant_webhook_url: str | None = None) -> str:
    """Deliver payload to tenant/global ERP webhook URL or deterministic local mock adapter."""
    webhook_url = (tenant_webhook_url or os.getenv("ERP_WEBHOOK_URL", "")).strip()
    if webhook_url:
        response = httpx.post(
            webhook_url,
            json=job.erp_payload,
            headers={"Idempotency-Key": job.idempotency_key},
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
) -> ErpDispatchSummary:
    """Flush pending and due retryable outbox jobs for a tenant via the circuit breaker."""
    now = utc_now()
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

    for job in jobs:
        if (
            not ignore_backoff
            and job.next_retry_at is not None
            and _as_utc(job.next_retry_at) > now
        ):
            continue

        if not erp_circuit_breaker.allow_request():
            skipped += 1
            continue

        processed += 1
        job.attempt_count += 1
        try:
            erp_ref = _deliver_to_erp(job, tenant_webhook_url=tenant_webhook_url)
            job.status = "synced"
            job.external_erp_ref = erp_ref
            job.last_error = None
            job.next_retry_at = None
            job.synced_at = utc_now()
            erp_circuit_breaker.record_success()
            synced += 1
        except Exception as exc:
            erp_circuit_breaker.record_failure()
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
                "circuit_state": erp_circuit_breaker.state,
            }
        },
    )
    return ErpDispatchSummary(
        processed=processed,
        synced=synced,
        retried=retried,
        failed=failed,
        skipped_circuit_open=skipped,
        circuit_state=erp_circuit_breaker.state,
    )
