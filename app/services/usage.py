"""Monthly per-tenant billing usage metering helpers."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import TenantUsage, utc_now


def current_billing_month() -> str:
    """Return current UTC billing month key formatted as YYYY-MM."""
    return utc_now().strftime("%Y-%m")


def get_or_default_tenant_usage(
    db: Session,
    tenant_id: str,
    billing_month: str | None = None,
) -> TenantUsage:
    """Return persisted TenantUsage for billing_month or an unsaved zeroed snapshot."""
    month = billing_month or current_billing_month()
    row = db.scalar(
        select(TenantUsage).where(
            TenantUsage.tenant_id == tenant_id,
            TenantUsage.billing_month == month,
        )
    )
    if row is not None:
        return row
    return TenantUsage(
        tenant_id=tenant_id,
        billing_month=month,
        events_ingested=0,
        events_quarantined=0,
        ai_extractions=0,
        erp_dispatches=0,
        updated_at=utc_now(),
    )


def record_tenant_usage(
    db: Session,
    tenant_id: str,
    *,
    events_ingested: int = 0,
    events_quarantined: int = 0,
    ai_extractions: int = 0,
    erp_dispatches: int = 0,
    billing_month: str | None = None,
) -> TenantUsage:
    """Atomically create/increment monthly usage counters on an active DB session."""
    month = billing_month or current_billing_month()
    row = db.scalar(
        select(TenantUsage).where(
            TenantUsage.tenant_id == tenant_id,
            TenantUsage.billing_month == month,
        )
    )
    if row is None:
        row = TenantUsage(
            tenant_id=tenant_id,
            billing_month=month,
            events_ingested=max(0, events_ingested),
            events_quarantined=max(0, events_quarantined),
            ai_extractions=max(0, ai_extractions),
            erp_dispatches=max(0, erp_dispatches),
            updated_at=utc_now(),
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            return row
        except IntegrityError:
            row = db.scalar(
                select(TenantUsage).where(
                    TenantUsage.tenant_id == tenant_id,
                    TenantUsage.billing_month == month,
                )
            )
            if row is None:
                raise

    row.events_ingested += max(0, events_ingested)
    row.events_quarantined += max(0, events_quarantined)
    row.ai_extractions += max(0, ai_extractions)
    row.erp_dispatches += max(0, erp_dispatches)
    row.updated_at = utc_now()
    return row
