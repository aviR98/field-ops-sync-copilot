"""Tests for JWT authentication, mocked live LLM extraction, pgvector dialect, and ERP outbox."""

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pgvector.sqlalchemy import Vector
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app
from app.models import EmbeddingVector, ProcessedEvent
from app.security import create_access_token
from app.services.erp_sync import erp_circuit_breaker


@pytest.fixture()
def db_and_client(tmp_path: Path) -> Generator[tuple[TestClient, Session], None, None]:
    """Provide an isolated SQLite DB session and FastAPI TestClient per test."""
    erp_circuit_breaker.reset()
    db_path = tmp_path / "test_auth_erp.db"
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
        with TestClient(app) as client:
            yield client, verify_session
    finally:
        verify_session.close()
        app.dependency_overrides.pop(get_db, None)
        erp_circuit_breaker.reset()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


def test_jwt_mode_enforces_bearer_tokens_and_blocks_forged_headers(
    db_and_client: tuple[TestClient, Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AUTH_MODE=jwt rejects unauthenticated requests and trusts only signed JWT claims."""
    client, _ = db_and_client
    secret = "test-prod-jwt-secret-key-at-least-32-bytes"
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET", secret)

    # 1. Missing token -> 401
    assert client.get("/events").status_code == 401
    # 2. Dev token issuer disabled in jwt mode -> 403
    assert client.post("/auth/token", json={"tenant_id": "t1", "role": "admin"}).status_code == 403
    # 3. Invalid signature / expired token -> 401
    bad_token = create_access_token(
        "tenant_x",
        "admin",
        secret="wrong-secret-key-at-least-32-bytes-long",
    )
    assert (
        client.get("/events", headers={"Authorization": f"Bearer {bad_token}"}).status_code == 401
    )
    expired_token = create_access_token("tenant_x", "admin", expires_minutes=-5, secret=secret)
    assert (
        client.get("/events", headers={"Authorization": f"Bearer {expired_token}"}).status_code
        == 401
    )

    # 4. Signed JWT wins even if forged X-Tenant-ID / X-Operator-Role headers are injected.
    tech_jwt = create_access_token("tenant_jwt", "field_tech", "tech-42", secret=secret)
    ingest_resp = client.post(
        "/ingest",
        headers={
            "Authorization": f"Bearer {tech_jwt}",
            "X-Tenant-ID": "forged_tenant",
            "X-Operator-Role": "admin",
        },
        json={
            "idempotency_key": "evt-jwt-1",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
            "raw_notes": "Routine barcode check completed normally.",
            "payload": {},
        },
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["record"]["tenant_id"] == "tenant_jwt"

    # field_tech JWT cannot dispatch ERP sync (403)
    assert (
        client.post(
            "/erp-sync/dispatch",
            headers={"Authorization": f"Bearer {tech_jwt}", "X-Operator-Role": "admin"},
        ).status_code
        == 403
    )

    # ops_manager JWT can dispatch and logs auth_scheme=jwt
    mgr_jwt = create_access_token("tenant_jwt", "ops_manager", "mgr-99", secret=secret)
    dispatch_resp = client.post(
        "/erp-sync/dispatch",
        headers={"Authorization": f"Bearer {mgr_jwt}"},
    )
    assert dispatch_resp.status_code == 200
    audit_resp = client.get("/audit-logs", headers={"Authorization": f"Bearer {mgr_jwt}"})
    assert audit_resp.status_code == 200
    assert audit_resp.json()["items"][0]["details"]["auth_scheme"] == "jwt"


def test_live_llm_client_receives_only_redacted_notes(
    db_and_client: tuple[TestClient, Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When LLM_API_KEY is set, outbound HTTP payload contains scrubbed text and zero PII."""
    client, _ = db_and_client
    captured_requests: list[dict[str, Any]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            content = json.dumps(
                {
                    "incident_category": "equipment_failure",
                    "urgency": "high",
                    "sku_codes": ["SKU-31415"],
                    "estimated_financial_impact_inr": 15000.0,
                    "recommended_action": "Dispatch technician to bay 3.",
                    "evidence_spans": ["Conveyor motor failed on SKU-31415"],
                    "confidence_score": 0.94,
                    "requires_human_review": False,
                }
            )
            return {"choices": [{"message": {"content": content}}]}

    def fake_post(url: str, **kwargs: Any) -> FakeResponse:
        captured_requests.append({"url": url, "json": kwargs.get("json")})
        return FakeResponse()

    monkeypatch.setenv("LLM_API_KEY", "sk-test-key")
    monkeypatch.setattr("app.services.extractor.httpx.post", fake_post)

    ingest = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-llm-pii-guard",
            "device_id": "zebra-01",
            "site_code": "MUM-ST-14",
            "raw_notes": (
                "Conveyor motor failed on SKU-31415 at bay 3; "
                "mgr Priya Nair (+91-9876543210, priya@corp.in)."
            ),
            "payload": {"sku": "SKU-31415"},
        },
    )
    event_id = ingest.json()["record"]["id"]

    extract = client.post(f"/events/{event_id}/extract")
    assert extract.status_code == 200
    body = extract.json()
    assert body["review_status"] == "auto_approved"
    assert len(captured_requests) == 1

    sent_prompt = json.dumps(captured_requests[0]["json"])
    assert "Priya Nair" not in sent_prompt
    assert "+91-9876543210" not in sent_prompt
    assert "priya@corp.in" not in sent_prompt
    assert "[REDACTED_PERSON]" in sent_prompt
    assert "[REDACTED_PHONE]" in sent_prompt
    assert "[REDACTED_EMAIL]" in sent_prompt


def test_embedding_persisted_and_dialect_selects_pgvector_on_postgres(
    db_and_client: tuple[TestClient, Session],
) -> None:
    """ProcessedEvent persists a 128-dim embedding and uses Vector(128) on Postgres dialect."""
    client, db = db_and_client
    vec_type = EmbeddingVector(128)
    assert isinstance(vec_type.load_dialect_impl(postgresql.dialect()), Vector)
    assert not isinstance(vec_type.load_dialect_impl(sqlite.dialect()), Vector)

    # Verify Postgres cosine_distance SQL compiles cleanly via pgvector comparator (no CAST).
    pg_sql = str(
        select(ProcessedEvent.id)
        .order_by(ProcessedEvent.embedding.cosine_distance([0.1] * 128))
        .compile(dialect=postgresql.dialect())
    )
    assert "<=>" in pg_sql
    assert "CAST" not in pg_sql

    resp = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-vec-1",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
            "raw_notes": "Freezer compressor outage in cold zone.",
            "payload": {"sku": "SKU-77777"},
        },
    )
    assert resp.status_code == 200
    event_id = resp.json()["record"]["id"]
    row = db.get(ProcessedEvent, event_id)
    assert row is not None
    assert row.embedding is not None
    assert len(row.embedding) == 128


def test_erp_outbox_enqueue_dispatch_and_circuit_breaker(
    db_and_client: tuple[TestClient, Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Approved insights enqueue to erp_sync_outbox, sync via webhook, and trip circuit breaker."""
    client, _ = db_and_client

    # 1. Routine event -> auto_approved -> automatically enqueued in erp_sync_outbox
    r1 = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-erp-auto",
            "device_id": "zebra-01",
            "site_code": "BLR-WH-01",
            "raw_notes": "Routine barcode audit verified normal at bay 2.",
            "payload": {},
        },
    )
    e1_id = r1.json()["record"]["id"]
    ext1 = client.post(f"/events/{e1_id}/extract").json()
    assert ext1["review_status"] == "auto_approved"

    outbox_before = client.get("/erp-sync/outbox", params={"status": "pending"}).json()
    assert outbox_before["total"] == 1

    # 2. High-value event -> needs_review -> NOT in outbox until approved by ops_manager
    r2 = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-erp-hitl",
            "device_id": "zebra-02",
            "site_code": "DEL-DC-03",
            "raw_notes": "URGENT shortage SKU-55111 worth ₹90,000.",
            "payload": {"sku": "SKU-55111"},
        },
    )
    e2_id = r2.json()["record"]["id"]
    ext2 = client.post(f"/events/{e2_id}/extract").json()
    assert ext2["review_status"] == "needs_review"
    assert client.get("/erp-sync/outbox").json()["total"] == 1

    client.post(f"/review-queue/{ext2['id']}/decision", json={"decision": "approved"})
    assert client.get("/erp-sync/outbox", params={"status": "pending"}).json()["total"] == 2

    # 3. Simulate ERP outage -> trips circuit breaker open after 3 consecutive failures
    monkeypatch.setenv("ERP_ADAPTER_MODE", "simulate_outage")
    for _ in range(3):
        client.post("/erp-sync/dispatch", params={"ignore_backoff": "true"})
    assert client.get("/erp-sync/circuit").json()["state"] == "open"

    # 4. Recover ERP & reset circuit -> webhook delivery succeeds
    erp_circuit_breaker.reset()
    monkeypatch.delenv("ERP_ADAPTER_MODE", raising=False)
    monkeypatch.setenv("ERP_WEBHOOK_URL", "https://erp.example.com/work-orders")
    monkeypatch.setattr(
        "app.url_guard.socket.getaddrinfo",
        lambda *_a, **_kw: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    class WebhookResp:
        content = b'{"erp_ref":"SAP-WO-9910"}'

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, str]:
            return {"erp_ref": "SAP-WO-9910"}

    monkeypatch.setattr("app.services.erp_sync.httpx.post", lambda *a, **kw: WebhookResp())

    # Re-enqueue a fresh event for clean webhook sync verification
    r3 = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-erp-webhook",
            "device_id": "zebra-03",
            "site_code": "HYD-WH-01",
            "raw_notes": "Routine thermal printer audit completed normally.",
            "payload": {},
        },
    )
    client.post(f"/events/{r3.json()['record']['id']}/extract")

    dispatch = client.post("/erp-sync/dispatch", params={"ignore_backoff": "true"})
    assert dispatch.status_code == 200
    assert dispatch.json()["synced"] >= 1
    assert dispatch.json()["circuit_state"] == "closed"

    synced_jobs = client.get("/erp-sync/outbox", params={"status": "synced"}).json()
    assert any(item["external_erp_ref"] == "SAP-WO-9910" for item in synced_jobs["items"])
