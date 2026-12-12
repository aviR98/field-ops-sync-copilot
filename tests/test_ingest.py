"""Integration tests for PostgreSQL/SQLite persistence and dead-letter quarantine."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app
from app.models import ProcessedEvent, QuarantinedEvent


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Provide an isolated SQLite database session per test via get_db override."""
    db_path = tmp_path / "test_field_ops.db"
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
    verify_session = testing_session_local()
    try:
        yield verify_session
    finally:
        verify_session.close()
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Create a FastAPI TestClient wired to the isolated test database."""
    with TestClient(app) as test_client:
        yield test_client


def test_health_check_returns_ok(client: TestClient) -> None:
    """GET /health returns 200 OK with service identity and timestamp."""
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "field-ops-sync-copilot"
    assert isinstance(body["timestamp"], str) and len(body["timestamp"]) > 0


def test_ingest_persists_valid_event_and_lists_via_events(
    client: TestClient,
    db_session: Session,
) -> None:
    """POST /ingest persists a valid AuditEvent and GET /events returns it."""
    payload = {
        "idempotency_key": "evt-blr-wh-01-0001",
        "device_id": "zebra-tc52-09",
        "site_code": "BLR-WH-01",
        "raw_notes": "Replaced barcode scanner cradle at bay 4.",
        "payload": {"sku": "SKU-90210", "quantity": 12, "battery_pct": 88},
    }
    response = client.post("/ingest", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ingested"
    assert body["idempotency_key"] == "evt-blr-wh-01-0001"
    assert body["record"]["site_code"] == "BLR-WH-01"

    total_rows = db_session.scalar(select(func.count(ProcessedEvent.id)))
    assert total_rows == 1

    events_response = client.get("/events", params={"site_code": "BLR-WH-01"})
    assert events_response.status_code == 200
    events_body = events_response.json()
    assert events_body["total"] == 1
    assert events_body["items"][0]["idempotency_key"] == "evt-blr-wh-01-0001"


def test_ingest_ignores_duplicate_idempotency_key_without_double_write(
    client: TestClient,
    db_session: Session,
) -> None:
    """Replaying an identical idempotency_key returns duplicate_ignored and writes once."""
    payload = {
        "idempotency_key": "evt-mum-st-14-retry",
        "device_id": "ipad-ops-03",
        "site_code": "MUM-ST-14",
        "raw_notes": "Cold storage temperature check logged offline.",
        "payload": {"temp_c": 3.4, "offline_queued": True},
    }

    first = client.post("/ingest", json=payload)
    second = client.post("/ingest", json=payload)

    assert first.status_code == 200
    assert first.json()["status"] == "ingested"

    assert second.status_code == 200
    assert second.json()["status"] == "duplicate_ignored"
    assert second.json()["idempotency_key"] == "evt-mum-st-14-retry"
    assert second.json()["record"]["id"] == first.json()["record"]["id"]

    total_rows = db_session.scalar(select(func.count(ProcessedEvent.id)))
    assert total_rows == 1


@pytest.mark.parametrize(
    "drifted_payload",
    [
        {"device_id": "legacy-handheld-01", "payload": {"quantity": -4}},
        {"idempotency_key": "", "device_id": "zebra-01", "site_code": "BLR-WH-01"},
        {
            "idempotency_key": "evt-drift-03",
            "device_id": "as400-bridge",
            "site_code": "DEL-DC-03",
            "payload": "ERP_ERR|QTY=-5|TS=12/31/2025",
        },
    ],
)
def test_ingest_quarantines_schema_drifted_payloads(
    client: TestClient,
    db_session: Session,
    drifted_payload: dict[str, object],
) -> None:
    """Schema-drifted payloads are persisted to quarantined_events with HTTP 202."""
    response = client.post("/ingest", json=drifted_payload)
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "quarantined"
    assert isinstance(body["quarantine_id"], int)
    assert len(body["error_reason"]) > 0

    assert db_session.scalar(select(func.count(ProcessedEvent.id))) == 0
    assert db_session.scalar(select(func.count(QuarantinedEvent.id))) == 1

    quarantine_list = client.get("/quarantine", params={"status": "quarantined"})
    assert quarantine_list.status_code == 200
    q_body = quarantine_list.json()
    assert q_body["total"] == 1
    assert q_body["items"][0]["id"] == body["quarantine_id"]


def test_quarantine_replay_promotes_patched_event_and_marks_replayed(
    client: TestClient,
    db_session: Session,
) -> None:
    """POST /quarantine/{id}/replay validates patched payload and promotes it."""
    drifted = {
        "idempotency_key": "evt-corrupt-replay-1",
        "device_id": "legacy-handheld-04",
        "raw_notes": "Missing site_code from legacy export.",
        "payload": {"sku": "SKU-55110", "quantity": 5},
    }
    quarantine_resp = client.post("/ingest", json=drifted)
    assert quarantine_resp.status_code == 202
    quarantine_id = quarantine_resp.json()["quarantine_id"]

    # Invalid patch must be rejected with 422 and keep status as quarantined.
    bad_patch_resp = client.post(f"/quarantine/{quarantine_id}/replay", json=drifted)
    assert bad_patch_resp.status_code == 422

    # Valid patched payload promotes into processed_events and marks replayed.
    patched = {**drifted, "site_code": "HYD-WH-01"}
    replay_resp = client.post(f"/quarantine/{quarantine_id}/replay", json=patched)
    assert replay_resp.status_code == 200
    replay_body = replay_resp.json()
    assert replay_body["status"] == "replayed"
    assert replay_body["quarantine_id"] == quarantine_id
    assert replay_body["ingest_status"] == "ingested"
    assert replay_body["record"]["site_code"] == "HYD-WH-01"

    assert db_session.scalar(select(func.count(ProcessedEvent.id))) == 1
    q_row = db_session.get(QuarantinedEvent, quarantine_id)
    assert q_row is not None
    assert q_row.status == "replayed"
    assert q_row.replayed_at is not None

    # Replaying an already-replayed quarantine record returns 409 Conflict.
    second_replay = client.post(f"/quarantine/{quarantine_id}/replay", json=patched)
    assert second_replay.status_code == 409


def test_replay_missing_quarantine_id_returns_404(client: TestClient) -> None:
    """Replaying a non-existent quarantine ID returns 404 Not Found."""
    resp = client.post(
        "/quarantine/999999/replay",
        json={
            "idempotency_key": "evt-missing",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
        },
    )
    assert resp.status_code == 404


def test_metrics_returns_tenant_telemetry_counts(client: TestClient) -> None:
    """GET /metrics aggregates processed, quarantined, and extracted counts per tenant."""
    client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-metrics-1",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
            "raw_notes": "URGENT shortage SKU-10001 worth ₹60,000; contact raj@ops.in.",
            "payload": {"sku": "SKU-10001"},
        },
    )
    client.post("/events/1/extract")
    client.post("/ingest", json={"device_id": "legacy-bad"})

    resp = client.get("/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "default_tenant"
    assert body["processed_events_total"] == 1
    assert body["quarantined_open_total"] == 1
    assert body["insights_needs_review_total"] == 1
    assert body["total_pii_redacted"] >= 1
