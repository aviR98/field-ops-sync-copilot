"""Tests for pre-LLM PII redaction, grounded extraction, and confidence routing."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, create_sqlalchemy_engine, get_db, init_db
from app.main import app
from app.services.extractor import ExtractedWorkOrder, extract_work_order, verify_grounding
from app.services.pii_redactor import redact_pii


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    """Create a TestClient backed by an isolated temporary SQLite DB."""
    db_path = tmp_path / "test_extract.db"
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


def test_pii_redactor_scrubs_phones_emails_and_named_persons() -> None:
    """PII redactor strips phone numbers, emails, and person names while keeping SKUs."""
    raw = (
        "URGENT: Damaged SKU-90210 reported by Priya Nair. "
        "mgr Rahul Sharma confirmed loss ₹65,000. "
        "Contact Priya on +91-9876543210 or ops.lead@example.com. "
        "Signed off by Deepa Verma."
    )
    result = redact_pii(raw)

    assert "[REDACTED_PHONE]" in result.redacted_text
    assert "[REDACTED_EMAIL]" in result.redacted_text
    assert "[REDACTED_PERSON]" in result.redacted_text
    assert "+91-9876543210" not in result.redacted_text
    assert "ops.lead@example.com" not in result.redacted_text
    assert "Priya Nair" not in result.redacted_text
    assert "Rahul Sharma" not in result.redacted_text
    assert "Deepa Verma" not in result.redacted_text
    # Business identifiers and currency must remain intact.
    assert "SKU-90210" in result.redacted_text
    assert "₹65,000" in result.redacted_text
    assert result.redaction_count >= 5
    assert set(result.entity_types_found) == {"EMAIL", "PHONE", "PERSON"}


def test_extractor_produces_grounded_evidence_spans_and_no_pii(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offline extractor extracts structured work order with verbatim evidence spans."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    raw = (
        "CRITICAL: Freezer compressor failed on SKU-44102 at dock 2; "
        "contact Vikram Rao at 9876543210 or vikram@coldchain.io."
    )
    redacted = redact_pii(raw)
    work_order = extract_work_order(redacted.redacted_text)

    assert work_order.incident_category == "equipment_failure"
    assert work_order.urgency == "critical"
    assert "SKU-44102" in work_order.sku_codes
    assert len(work_order.evidence_spans) >= 1
    for span in work_order.evidence_spans:
        assert span in redacted.redacted_text
        assert "9876543210" not in span
        assert "vikram@coldchain.io" not in span


def test_grounding_verifier_downgrades_ungrounded_evidence_spans() -> None:
    """Hallucinated evidence spans not in redacted_text force confidence < 0.70 and HITL."""
    redacted_text = "Routine scanner calibration verified at bay 4."
    hallucinated = ExtractedWorkOrder(
        incident_category="equipment_failure",
        urgency="high",
        sku_codes=["SKU-99999"],
        estimated_financial_impact_inr=1200.0,
        recommended_action="Replace scanner motor immediately.",
        evidence_spans=["compressor exploded in aisle 9"],
        confidence_score=0.95,
        requires_human_review=False,
    )
    verified = verify_grounding(hallucinated, redacted_text)

    assert verified.confidence_score < 0.70
    assert verified.requires_human_review is True


def test_high_value_impact_routes_to_human_review_queue(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Events over ₹50,000 route to needs_review and appear on GET /review-queue."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    high_value_ingest = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-high-val-001",
            "device_id": "zebra-tc52-01",
            "site_code": "BLR-WH-01",
            "raw_notes": (
                "URGENT shortage of SKU-77210 worth ₹75,000; "
                "mgr Ananya Singh notified at +91 9811122233."
            ),
            "payload": {"sku": "SKU-77210", "quantity": 15},
        },
    )
    assert high_value_ingest.status_code == 200
    high_event_id = high_value_ingest.json()["record"]["id"]

    routine_ingest = client.post(
        "/ingest",
        json={
            "idempotency_key": "evt-routine-002",
            "device_id": "zebra-tc52-02",
            "site_code": "BLR-WH-02",
            "raw_notes": "Routine barcode audit completed normally at station 3.",
            "payload": {"quantity": 10},
        },
    )
    assert routine_ingest.status_code == 200
    routine_event_id = routine_ingest.json()["record"]["id"]

    high_extract = client.post(f"/events/{high_event_id}/extract")
    assert high_extract.status_code == 200
    high_body = high_extract.json()
    assert high_body["review_status"] == "needs_review"
    assert high_body["pii_redacted_count"] >= 2
    assert "+91 9811122233" not in high_body["redacted_notes"]
    assert "Ananya Singh" not in high_body["redacted_notes"]
    assert high_body["structured_data"]["estimated_financial_impact_inr"] == 75000.0
    assert high_body["structured_data"]["requires_human_review"] is True

    routine_extract = client.post(f"/events/{routine_event_id}/extract")
    assert routine_extract.status_code == 200
    assert routine_extract.json()["review_status"] == "auto_approved"

    queue_resp = client.get("/review-queue", params={"status": "needs_review"})
    assert queue_resp.status_code == 200
    queue_body = queue_resp.json()
    assert queue_body["total"] == 1
    assert queue_body["items"][0]["event_id"] == high_event_id
