"""Tests for HMAC webhook signatures, Postgres upsert sink, Slack HITL alerts, and metering."""

import hashlib
import hmac
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    """Create a TestClient backed by an isolated temporary SQLite DB."""
    db_path = tmp_path / "test_sinks_usage.db"
    test_engine = create_sqlalchemy_engine(f"sqlite:///{db_path}")
    testing_session_local = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    init_db(bind_engine=test_engine)

    def override_get_db() -> Generator[Session, None, None]:
        session = testing_session_local()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


def test_per_tenant_hmac_webhook_signature_and_secret_rotation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Webhook sink signs canonical body using per-tenant webhook_signing_secret."""
    monkeypatch.delenv("ERP_WEBHOOK_SIGNING_SECRET", raising=False)
    monkeypatch.setattr(
        "app.url_guard.socket.getaddrinfo",
        lambda *_a, **_kw: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    headers = {"X-Tenant-ID": "hmac_co", "X-Operator-Role": "ops_manager"}
    cfg = client.put(
        "/tenant/config",
        headers=headers,
        json={
            "sink_type": "webhook",
            "erp_webhook_url": "https://erp.example.com/ingest-hook",
        },
    )
    assert cfg.status_code == 200
    secret_v1 = cfg.json()["webhook_signing_secret"]
    assert secret_v1.startswith("whsec_")

    rotated = client.post("/tenant/config/rotate-signing-secret", headers=headers)
    assert rotated.status_code == 200
    secret_v2 = rotated.json()["webhook_signing_secret"]
    assert secret_v2 != secret_v1

    captured: list[dict[str, Any]] = []

    class FakeResp:
        content = b'{"erp_ref":"ERP-HMAC-9"}'

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, str]:
            return {"erp_ref": "ERP-HMAC-9"}

    def fake_post(url: str, **kwargs: Any) -> FakeResp:
        captured.append({"url": url, "headers": kwargs["headers"], "content": kwargs["content"]})
        return FakeResp()

    monkeypatch.setattr("app.services.erp_sync.httpx.post", fake_post)

    ev = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "hmac-evt-1",
            "device_id": "zebra-1",
            "site_code": "BLR-WH-01",
            "raw_notes": "Routine shelf scan verified normal.",
            "payload": {},
        },
    ).json()["record"]
    assert client.post(f"/events/{ev['id']}/extract", headers=headers).status_code == 200

    disp = client.post("/erp-sync/dispatch", headers=headers)
    assert disp.status_code == 200
    assert disp.json()["synced"] == 1

    expected_sig = hmac.new(
        secret_v2.encode("utf-8"),
        captured[0]["content"],
        hashlib.sha256,
    ).hexdigest()
    assert captured[0]["headers"]["X-FieldOps-Signature"] == f"sha256={expected_sig}"


def test_postgres_upsert_sink_writes_idempotently_into_buyer_table(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """postgres_upsert sink creates target_table_name and performs ON CONFLICT upsert."""
    buyer_db = tmp_path / "buyer_warehouse.db"
    buyer_dsn = f"sqlite:///{buyer_db}"
    headers = {"X-Tenant-ID": "upsert_co", "X-Operator-Role": "ops_manager"}

    cfg = client.put(
        "/tenant/config",
        headers=headers,
        json={
            "sink_type": "postgres_upsert",
            "target_postgres_dsn": buyer_dsn,
            "target_table_name": "buyer_work_orders",
        },
    )
    assert cfg.status_code == 200
    assert cfg.json()["has_target_postgres_dsn"] is True

    ev = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "upsert-evt-1",
            "device_id": "zebra-8",
            "site_code": "MUM-DC-02",
            "raw_notes": "Routine pallet audit verified normal at bay 2.",
            "payload": {"sku": "SKU-5510"},
        },
    ).json()["record"]
    assert client.post(f"/events/{ev['id']}/extract", headers=headers).status_code == 200

    disp = client.post("/erp-sync/dispatch", headers=headers)
    assert disp.status_code == 200
    assert disp.json()["synced"] == 1

    check_engine = create_sqlalchemy_engine(buyer_dsn)
    try:
        with check_engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT idempotency_key, site_code, incident_category "
                    "FROM buyer_work_orders"
                )
            ).fetchall()
            assert len(rows) == 1
            assert rows[0][0] == "erp-upsert_co-upsert-evt-1"
            assert rows[0][1] == "MUM-DC-02"
            assert rows[0][2] == "routine_audit"
    finally:
        check_engine.dispose()


def test_slack_hitl_alert_and_usage_metering(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Critical/high-impact escalations trigger redacted Slack Block Kit alerts and meter usage."""
    monkeypatch.setattr(
        "app.url_guard.socket.getaddrinfo",
        lambda *_a, **_kw: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    headers = {"X-Tenant-ID": "meter_co", "X-Operator-Role": "ops_manager"}
    cfg = client.put(
        "/tenant/config",
        headers=headers,
        json={
            "slack_alert_webhook_url": "https://hooks.slack.com/services/T00/B00/SECRET",
            "monthly_event_quota": 500,
        },
    )
    assert cfg.status_code == 200

    slack_posts: list[dict[str, Any]] = []

    class FakeSlackResp:
        def raise_for_status(self) -> None:
            return None

    def fake_slack_post(url: str, **kwargs: Any) -> FakeSlackResp:
        slack_posts.append({"url": url, "json": kwargs.get("json")})
        return FakeSlackResp()

    monkeypatch.setattr("app.services.alerts.httpx.post", fake_slack_post)

    # Test-alert endpoint fires Block Kit message
    test_alert = client.post("/tenant/test-alert", headers=headers)
    assert test_alert.status_code == 200
    assert test_alert.json()["delivered"] is True
    assert len(slack_posts) == 1
    assert "[TEST ALERT]" in slack_posts[0]["json"]["text"]

    # 1. Valid critical high-value incident with PII -> 1 ingested, 1 extraction, Slack alert fires
    ev1 = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "meter-crit-1",
            "device_id": "zebra-01",
            "site_code": "DEL-WH-01",
            "raw_notes": (
                "CRITICAL shortage SKU-99900 worth ₹90,000; "
                "contact mgr Ravi on +91-9876543210."
            ),
            "payload": {},
        },
    ).json()["record"]
    assert client.post(f"/events/{ev1['id']}/extract", headers=headers).status_code == 200
    assert len(slack_posts) == 2
    alert_text = str(slack_posts[1]["json"])
    assert "9876543210" not in alert_text
    assert "[REDACTED_PHONE]" in alert_text

    # 2. Routine valid event -> auto_approved + dispatched -> +1 ingested/extracted/dispatched
    ev2 = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "meter-ok-2",
            "device_id": "zebra-02",
            "site_code": "DEL-WH-01",
            "raw_notes": "Routine barcode scan verified normal.",
            "payload": {},
        },
    ).json()["record"]
    assert client.post(f"/events/{ev2['id']}/extract", headers=headers).status_code == 200
    assert client.post("/erp-sync/dispatch", headers=headers).status_code == 200

    # 3. Drifted event -> +1 quarantined
    assert (
        client.post(
            "/ingest",
            headers=headers,
            json={"idempotency_key": "meter-bad-3", "device_id": "old"},
        ).status_code
        == 202
    )

    usage = client.get("/tenant/usage", headers=headers)
    assert usage.status_code == 200
    u_data = usage.json()
    assert u_data["events_ingested"] == 2
    assert u_data["events_quarantined"] == 1
    assert u_data["ai_extractions"] == 2
    assert u_data["erp_dispatches"] == 1
    assert u_data["monthly_event_quota"] == 500
    assert u_data["utilization_pct"] == 0.4
