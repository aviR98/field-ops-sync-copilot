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
    """Tenant secret beats global env fallback, masks on GET, and reveals once on create/rotate."""
    monkeypatch.setenv("ERP_WEBHOOK_SIGNING_SECRET", "global-fallback-must-not-win")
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
    secret_v1 = cfg.json()["revealed_webhook_signing_secret"]
    assert secret_v1.startswith("whsec_")
    assert "••••••••" in cfg.json()["webhook_signing_secret"]

    # Normal GET /tenant/config never reveals the raw signing secret
    read_cfg = client.get("/tenant/config", headers=headers)
    assert read_cfg.status_code == 200
    assert read_cfg.json()["revealed_webhook_signing_secret"] is None
    assert "••••••••" in read_cfg.json()["webhook_signing_secret"]
    assert secret_v1 not in read_cfg.json()["webhook_signing_secret"]

    rotated = client.post("/tenant/config/rotate-signing-secret", headers=headers)
    assert rotated.status_code == 200
    secret_v2 = rotated.json()["revealed_webhook_signing_secret"]
    assert secret_v2 != secret_v1
    assert "••••••••" in rotated.json()["webhook_signing_secret"]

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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """postgres_upsert requires ALLOW_SQLITE_SINK for local SQLite and blocks altered *** DSNs."""
    buyer_db = tmp_path / "buyer_warehouse.db"
    buyer_dsn = f"sqlite:///{buyer_db}"
    headers = {"X-Tenant-ID": "upsert_co", "X-Operator-Role": "ops_manager"}

    # SQLite target sink is disabled by default unless ALLOW_SQLITE_SINK=true
    monkeypatch.delenv("ALLOW_SQLITE_SINK", raising=False)
    blocked_sqlite = client.put(
        "/tenant/config",
        headers=headers,
        json={"sink_type": "postgres_upsert", "target_postgres_dsn": buyer_dsn},
    )
    assert blocked_sqlite.status_code == 422

    monkeypatch.setenv("ALLOW_SQLITE_SINK", "true")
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

    # Altered masked *** Postgres DSN cannot bypass SSRF validation or drop host edits
    altered_masked = client.put(
        "/tenant/config",
        headers=headers,
        json={
            "sink_type": "postgres_upsert",
            "target_postgres_dsn": "postgresql+psycopg://user:***@127.0.0.1:5432/erp",
        },
    )
    assert altered_masked.status_code == 422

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


def test_monthly_event_quota_blocks_excess_new_events_but_allows_idempotent_retries(
    client: TestClient,
) -> None:
    """Exceeding monthly_event_quota blocks new writes/quarantines with 429 while replays pass."""
    headers = {"X-Tenant-ID": "quota_co", "X-Operator-Role": "ops_manager"}
    cfg = client.put(
        "/tenant/config",
        headers=headers,
        json={"monthly_event_quota": 100},
    )
    assert cfg.status_code == 200

    # Ingest 100 events in one batch (exact quota limit)
    batch_payload = [
        {
            "idempotency_key": f"quota-evt-{i}",
            "device_id": "zebra-q1",
            "site_code": "BLR-WH-01",
            "raw_notes": "Routine barcode scan.",
            "payload": {"idx": i},
        }
        for i in range(100)
    ]
    batch_res = client.post("/ingest/batch", headers=headers, json=batch_payload)
    assert batch_res.status_code == 200
    assert batch_res.json()["ingested"] == 100

    # Idempotent retry of existing key still succeeds at 100% quota
    retry_res = client.post("/ingest", headers=headers, json=batch_payload[0])
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "duplicate_ignored"

    # 101st new event is rejected with HTTP 429
    over_res = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "quota-evt-over",
            "device_id": "zebra-q1",
            "site_code": "BLR-WH-01",
            "raw_notes": "Overflow event.",
            "payload": {},
        },
    )
    assert over_res.status_code == 429

    # Schema-drifted payload past quota is also rejected with 429
    over_quarantine = client.post(
        "/ingest",
        headers=headers,
        json={"idempotency_key": "quota-bad-over", "device_id": "legacy"},
    )
    assert over_quarantine.status_code == 429
