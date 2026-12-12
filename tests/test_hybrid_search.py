"""Tests for tenant-isolated RRF hybrid search, RBAC enforcement, and immutable audit logs."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    """Create a TestClient backed by an isolated temporary SQLite DB."""
    db_path = tmp_path / "test_hybrid_rbac.db"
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


def test_exact_sku_keyword_match_ranks_first(client: TestClient) -> None:
    """Exact SKU queries rank the matching event #1 via lexical + RRF boost."""
    headers = {"X-Tenant-ID": "tenant_alpha", "X-Operator-Role": "field_tech"}
    client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "evt-sku-1",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
            "raw_notes": "Barcode scanner cradle broken at dock 1.",
            "payload": {"sku": "SKU-11111"},
        },
    )
    target = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "evt-sku-2",
            "device_id": "zebra-02",
            "site_code": "MUM-ST-14",
            "raw_notes": "Pallet discrepancy found for SKU-90210; contact priya@ops.in.",
            "payload": {"sku": "SKU-90210"},
        },
    )
    target_id = target.json()["record"]["id"]

    resp = client.get("/search", headers=headers, params={"q": "SKU-90210"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "tenant_alpha"
    assert body["total"] >= 1
    assert body["hits"][0]["event_id"] == target_id
    assert body["hits"][0]["lexical_score"] > 0.0
    assert "priya@ops.in" not in body["hits"][0]["redacted_snippet"]


def test_semantic_query_finds_conceptually_related_incident(client: TestClient) -> None:
    """Semantic similarity retrieves conceptually related events without exact word overlap."""
    headers = {"X-Tenant-ID": "tenant_alpha", "X-Operator-Role": "field_tech"}
    cooling_event = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "evt-sem-cooling",
            "device_id": "sensor-gw-01",
            "site_code": "DEL-DC-03",
            "raw_notes": "Freezer compressor stopped cooling in bay 2.",
            "payload": {"temp_c": 14.2},
        },
    )
    cooling_id = cooling_event.json()["record"]["id"]

    client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "evt-sem-printer",
            "device_id": "zebra-05",
            "site_code": "BLR-WH-01",
            "raw_notes": "Routine thermal label paper reload completed.",
            "payload": {"rolls": 2},
        },
    )

    resp = client.get(
        "/search",
        headers=headers,
        params={"q": "refrigeration unit malfunction"},
    )
    assert resp.status_code == 200
    hits = resp.json()["hits"]
    assert len(hits) >= 1
    assert hits[0]["event_id"] == cooling_id
    assert hits[0]["semantic_score"] > 0.0


def test_tenant_a_never_sees_tenant_b_events(client: TestClient) -> None:
    """Strict tenant_id isolation prevents cross-tenant leakage across search and read APIs."""
    headers_a = {"X-Tenant-ID": "tenant_a", "X-Operator-Role": "ops_manager"}
    headers_b = {"X-Tenant-ID": "tenant_b", "X-Operator-Role": "ops_manager"}

    resp_a = client.post(
        "/ingest",
        headers=headers_a,
        json={
            "idempotency_key": "evt-ta-1",
            "device_id": "zebra-a",
            "site_code": "BLR-WH-01",
            "raw_notes": "Alpha warehouse SKU-55555 audit completed.",
            "payload": {"sku": "SKU-55555"},
        },
    )
    resp_b = client.post(
        "/ingest",
        headers=headers_b,
        json={
            "idempotency_key": "evt-tb-1",
            "device_id": "zebra-b",
            "site_code": "MUM-ST-14",
            "raw_notes": "Secret tenant_b incident SKU-99988 compressor fire.",
            "payload": {"sku": "SKU-99988"},
        },
    )
    event_b_id = resp_b.json()["record"]["id"]
    assert resp_a.status_code == 200

    search_a = client.get("/search", headers=headers_a, params={"q": "SKU-99988 compressor"})
    assert search_a.status_code == 200
    assert search_a.json()["total"] == 0

    events_a = client.get("/events", headers=headers_a)
    assert events_a.status_code == 200
    assert events_a.json()["total"] == 1
    assert events_a.json()["items"][0]["tenant_id"] == "tenant_a"

    cross_extract = client.post(f"/events/{event_b_id}/extract", headers=headers_a)
    assert cross_extract.status_code == 404


def test_rbac_blocks_field_tech_and_records_immutable_audit_logs(client: TestClient) -> None:
    """RBAC rejects field_tech on sensitive actions and logs ops_manager/admin mutations."""
    tech_headers = {
        "X-Tenant-ID": "tenant_sec",
        "X-Operator-Role": "field_tech",
        "X-Operator-ID": "tech-07",
    }
    mgr_headers = {
        "X-Tenant-ID": "tenant_sec",
        "X-Operator-Role": "ops_manager",
        "X-Operator-ID": "mgr-01",
    }
    admin_headers = {
        "X-Tenant-ID": "tenant_sec",
        "X-Operator-Role": "admin",
        "X-Operator-ID": "admin-01",
    }

    # 1. Quarantine a drifted event as field_tech, then verify field_tech cannot replay it.
    q_resp = client.post(
        "/ingest",
        headers=tech_headers,
        json={"idempotency_key": "evt-q-rbac", "device_id": "legacy-01"},
    )
    assert q_resp.status_code == 202
    q_id = q_resp.json()["quarantine_id"]

    blocked_replay = client.post(
        f"/quarantine/{q_id}/replay",
        headers=tech_headers,
        json={
            "idempotency_key": "evt-q-rbac",
            "device_id": "legacy-01",
            "site_code": "HYD-WH-01",
            "raw_notes": "CRITICAL shortage SKU-88112 worth ₹75,000.",
            "payload": {"sku": "SKU-88112"},
        },
    )
    assert blocked_replay.status_code == 403

    # 2. ops_manager replays the quarantined event -> writes quarantine_replay AuditLog.
    allowed_replay = client.post(
        f"/quarantine/{q_id}/replay",
        headers=mgr_headers,
        json={
            "idempotency_key": "evt-q-rbac",
            "device_id": "legacy-01",
            "site_code": "HYD-WH-01",
            "raw_notes": "CRITICAL shortage SKU-88112 worth ₹75,000.",
            "payload": {"sku": "SKU-88112"},
        },
    )
    assert allowed_replay.status_code == 200
    event_id = allowed_replay.json()["record"]["id"]

    # 3. Extract insight -> routes to needs_review; field_tech cannot approve, ops_manager can.
    insight = client.post(f"/events/{event_id}/extract", headers=tech_headers).json()
    insight_id = insight["id"]
    assert insight["review_status"] == "needs_review"

    blocked_decision = client.post(
        f"/review-queue/{insight_id}/decision",
        headers=tech_headers,
        json={"decision": "approved"},
    )
    assert blocked_decision.status_code == 403

    allowed_decision = client.post(
        f"/review-queue/{insight_id}/decision",
        headers=mgr_headers,
        json={"decision": "approved", "reviewer_note": "Verified loss with site lead."},
    )
    assert allowed_decision.status_code == 200
    assert allowed_decision.json()["review_status"] == "approved"

    # 4. Data export blocked for field_tech, allowed for admin -> writes data_export AuditLog.
    assert client.get("/events/export", headers=tech_headers).status_code == 403
    export_resp = client.get("/events/export", headers=admin_headers)
    assert export_resp.status_code == 200
    assert export_resp.json()["exported_count"] == 1

    # 5. Verify all 3 sensitive actions appear in immutable AuditLog.
    audit_resp = client.get("/audit-logs", headers=admin_headers)
    assert audit_resp.status_code == 200
    actions = {item["action"] for item in audit_resp.json()["items"]}
    assert actions == {"quarantine_replay", "review_decision", "data_export"}
