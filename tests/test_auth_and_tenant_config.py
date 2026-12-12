"""Tests for 409 payload-hash conflict, demo login JWT, API keys, tenant rules, and Ollama."""

import json
from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app
from app.services.extractor import extract_work_order


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    """Create a TestClient backed by an isolated temporary SQLite DB."""
    db_path = tmp_path / "test_auth_tenant.db"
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


def test_idempotency_payload_hash_returns_409_on_mutation(client: TestClient) -> None:
    """Same idempotency_key + same body returns 200 duplicate; mutated body returns 409."""
    payload_a = {
        "idempotency_key": "idem-hash-101",
        "device_id": "zebra-01",
        "site_code": "BLR-WH-01",
        "raw_notes": "Routine barcode audit ok at bay 1.",
        "payload": {"sku": "SKU-1001", "qty": 5},
    }
    res1 = client.post("/ingest", json=payload_a)
    assert res1.status_code == 200
    assert res1.json()["status"] == "ingested"
    assert res1.json()["record"]["payload_hash"]

    # Exact replay -> 200 duplicate_ignored
    res2 = client.post("/ingest", json=payload_a)
    assert res2.status_code == 200
    assert res2.json()["status"] == "duplicate_ignored"

    # Mutated payload with same idempotency_key -> 409 Conflict
    payload_mutated = {
        **payload_a,
        "payload": {"sku": "SKU-1001", "qty": 99},
    }
    res3 = client.post("/ingest", json=payload_mutated)
    assert res3.status_code == 409
    assert res3.json()["status"] == "idempotency_conflict"
    assert res3.json()["idempotency_key"] == "idem-hash-101"


def test_demo_login_jwt_and_passcode_guard(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /auth/demo-login requires explicit opt-in + DEMO_PASSCODE in AUTH_MODE=jwt."""
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    monkeypatch.delenv("ENABLE_DEMO_LOGIN", raising=False)
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET", "test-hs256-signing-secret-with-32-bytes!!")

    # Disabled by default in strict JWT mode -> 403
    disabled_res = client.post(
        "/auth/demo-login",
        json={
            "email": "manager@blr-ops.in",
            "tenant_id": "tenant_alpha",
            "role": "ops_manager",
        },
    )
    assert disabled_res.status_code == 403

    # Still blocked without DEMO_PASSCODE even if ENABLE_DEMO_LOGIN=true -> 403
    monkeypatch.setenv("ENABLE_DEMO_LOGIN", "true")
    no_passcode_res = client.post(
        "/auth/demo-login",
        json={
            "email": "manager@blr-ops.in",
            "tenant_id": "tenant_alpha",
            "role": "ops_manager",
        },
    )
    assert no_passcode_res.status_code == 403

    # Enabled + configured DEMO_PASSCODE -> rejects wrong passcode (401) and accepts valid one
    monkeypatch.setenv("DEMO_PASSCODE", "secret-demo-99")
    bad_pw = client.post(
        "/auth/demo-login",
        json={"email": "a@b.com", "tenant_id": "default_tenant", "role": "admin"},
    )
    assert bad_pw.status_code == 401

    login_res = client.post(
        "/auth/demo-login",
        json={
            "email": "manager@blr-ops.in",
            "tenant_id": "tenant_alpha",
            "role": "ops_manager",
            "demo_passcode": "secret-demo-99",
        },
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert body["user"]["tenant_id"] == "tenant_alpha"
    assert body["user"]["role"] == "ops_manager"

    # Unauthenticated request rejected when AUTH_MODE=jwt
    assert client.get("/events").status_code == 401

    # Bearer token unlocks tenant-scoped endpoints
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    ingest_res = client.post(
        "/ingest",
        headers=headers,
        json={
            "idempotency_key": "jwt-evt-1",
            "device_id": "tc52-09",
            "site_code": "MUM-ST-02",
            "raw_notes": "Routine shelf scan normal.",
            "payload": {},
        },
    )
    assert ingest_res.status_code == 200
    assert ingest_res.json()["record"]["tenant_id"] == "tenant_alpha"

    good_pw = client.post(
        "/auth/demo-login",
        json={
            "email": "a@b.com",
            "tenant_id": "default_tenant",
            "role": "admin",
            "demo_passcode": "secret-demo-99",
        },
    )
    assert good_pw.status_code == 200


def test_api_key_lifecycle_rbac_and_revocation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Admins can mint and revoke X-API-Key credentials for machine-to-machine ingestion."""
    monkeypatch.setenv("AUTH_MODE", "headers")

    # ops_manager cannot mint API keys (admin only)
    forbidden = client.post(
        "/tenant/api-keys",
        headers={"X-Tenant-ID": "acme", "X-Operator-Role": "ops_manager"},
        json={"label": "scanner-fleet", "role": "field_tech"},
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/tenant/api-keys",
        headers={"X-Tenant-ID": "acme", "X-Operator-Role": "admin"},
        json={"label": "scanner-fleet", "role": "field_tech"},
    )
    assert created.status_code == 200
    created_data = created.json()
    raw_key = created_data["api_key"]
    key_id = created_data["record"]["id"]
    assert raw_key.startswith("fops_live_")

    # Enforce strict JWT/API-key mode and ingest with X-API-Key
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_SECRET", "test-hs256-signing-secret-with-32-bytes!!")
    ingest_res = client.post(
        "/ingest",
        headers={"X-API-Key": raw_key},
        json={
            "idempotency_key": "apikey-evt-1",
            "device_id": "honeywell-01",
            "site_code": "DEL-WH-04",
            "raw_notes": "Routine dock verification normal.",
            "payload": {},
        },
    )
    assert ingest_res.status_code == 200
    assert ingest_res.json()["record"]["tenant_id"] == "acme"

    # Admin JWT revokes the API key -> X-API-Key returns 401
    monkeypatch.setenv("ENABLE_DEMO_LOGIN", "true")
    monkeypatch.setenv("DEMO_PASSCODE", "acme-demo-passcode")
    admin_jwt = client.post(
        "/auth/demo-login",
        json={
            "email": "admin@acme.io",
            "tenant_id": "acme",
            "role": "admin",
            "demo_passcode": "acme-demo-passcode",
        },
    ).json()["access_token"]
    revoke_res = client.delete(
        f"/tenant/api-keys/{key_id}",
        headers={"Authorization": f"Bearer {admin_jwt}"},
    )
    assert revoke_res.status_code == 200

    rejected = client.post(
        "/ingest",
        headers={"X-API-Key": raw_key},
        json={
            "idempotency_key": "apikey-evt-2",
            "device_id": "honeywell-01",
            "site_code": "DEL-WH-04",
            "raw_notes": "Routine dock verification normal.",
            "payload": {},
        },
    )
    assert rejected.status_code == 401


def test_tenant_config_thresholds_control_hitl_routing(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PUT /tenant/config updates per-tenant financial thresholds evaluated during extraction."""
    monkeypatch.setenv("AUTH_MODE", "headers")
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    # field_tech cannot modify tenant config
    tech_put = client.put(
        "/tenant/config",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "field_tech"},
        json={"financial_escalation_threshold_inr": 10000.0},
    )
    assert tech_put.status_code == 403

    # Default config returns 50,000 INR threshold (ops_manager/admin only)
    assert (
        client.get(
            "/tenant/config",
            headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "field_tech"},
        ).status_code
        == 403
    )
    default_cfg = client.get(
        "/tenant/config",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "ops_manager"},
    )
    assert default_cfg.status_code == 200
    assert default_cfg.json()["financial_escalation_threshold_inr"] == 50000.0

    # Ingest a ₹15,000 event -> auto_approved under 50,000 threshold
    evt = client.post(
        "/ingest",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "field_tech"},
        json={
            "idempotency_key": "cfg-route-1",
            "device_id": "zebra-12",
            "site_code": "BLR-ST-09",
            "raw_notes": "URGENT shortage SKU-55012 worth ₹15,000 at bay 3.",
            "payload": {"sku": "SKU-55012"},
        },
    ).json()["record"]

    ext_default = client.post(
        f"/events/{evt['id']}/extract",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "field_tech"},
    )
    assert ext_default.status_code == 200
    assert ext_default.json()["review_status"] == "auto_approved"

    # Ops manager lowers threshold to ₹10,000 and forces re-extraction -> needs_review
    upd = client.put(
        "/tenant/config",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "ops_manager"},
        json={"financial_escalation_threshold_inr": 10000.0},
    )
    assert upd.status_code == 200
    assert upd.json()["financial_escalation_threshold_inr"] == 10000.0

    ext_strict = client.post(
        f"/events/{evt['id']}/extract?force=true",
        headers={"X-Tenant-ID": "retail_co", "X-Operator-Role": "ops_manager"},
    )
    assert ext_strict.status_code == 200
    assert ext_strict.json()["review_status"] == "needs_review"


def test_ollama_provider_extracts_and_verifies_grounding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When llm_provider='ollama', extractor calls Ollama /api/generate and verifies spans."""
    sample_note = "Freezer unit compressor failed on SKU-77881 at dock 1."
    mock_payload = {
        "incident_category": "equipment_failure",
        "urgency": "high",
        "sku_codes": ["SKU-77881"],
        "estimated_financial_impact_inr": 12000.0,
        "recommended_action": "Dispatch refrigeration technician.",
        "evidence_spans": ["compressor failed on SKU-77881"],
        "confidence_score": 0.94,
        "requires_human_review": False,
    }
    mock_response = MagicMock()
    mock_response.json.return_value = {"response": json.dumps(mock_payload)}
    mock_response.raise_for_status.return_value = None

    captured_urls: list[str] = []

    def fake_post(url: str, **_kwargs: object) -> MagicMock:
        captured_urls.append(url)
        return mock_response

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama-local:11434")
    monkeypatch.setattr("app.services.extractor.httpx.post", fake_post)

    result = extract_work_order(sample_note, llm_provider="ollama")
    assert captured_urls == ["http://ollama-local:11434/api/generate"]
    assert result.incident_category == "equipment_failure"
    assert result.confidence_score == 0.94
    assert result.requires_human_review is False
