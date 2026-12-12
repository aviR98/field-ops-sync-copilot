"""Tests for rule-based bulk quarantine auto-healing and CSV/JSONL/JSON batch ingestion."""

import json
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
    db_path = tmp_path / "test_bulk_batch.db"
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


def test_bulk_heal_quarantine_renames_fields_applies_defaults_and_logs_audit(
    client: TestClient,
) -> None:
    """POST /quarantine/bulk-heal promotes healable rows while leaving broken ones quarantined."""
    headers = {"X-Tenant-ID": "bulk_co", "X-Operator-Role": "ops_manager"}

    # Row 1 & 2: legacy AS400 uses 'warehouse_id' instead of 'site_code' and lacks 'payload'
    for idx in (1, 2):
        res = client.post(
            "/ingest",
            headers=headers,
            json={
                "idempotency_key": f"legacy-heal-{idx}",
                "device_id": "as400-batch",
                "warehouse_id": "BLR-WH-09",
                "raw_notes": f"Legacy export batch row {idx}",
            },
        )
        assert res.status_code == 202

    # Row 3: missing idempotency_key cannot be healed by warehouse_id -> site_code rule alone
    unhealable = client.post(
        "/ingest",
        headers=headers,
        json={
            "device_id": "as400-batch",
            "warehouse_id": "BLR-WH-09",
            "raw_notes": "Unhealable row without idempotency key",
        },
    )
    assert unhealable.status_code == 202

    # field_tech is blocked by RBAC
    assert (
        client.post(
            "/quarantine/bulk-heal",
            headers={"X-Tenant-ID": "bulk_co", "X-Operator-Role": "field_tech"},
            json={
                "field_renames": {"warehouse_id": "site_code"},
                "default_values": {"payload": {}},
            },
        ).status_code
        == 403
    )

    heal_res = client.post(
        "/quarantine/bulk-heal",
        headers=headers,
        json={
            "field_renames": {"warehouse_id": "site_code"},
            "default_values": {"payload": {}},
        },
    )
    assert heal_res.status_code == 200
    summary = heal_res.json()
    assert summary == {"matched": 3, "replayed": 2, "still_quarantined": 1}

    events = client.get("/events", headers=headers).json()
    assert events["total"] == 2

    open_q = client.get("/quarantine?status=quarantined", headers=headers).json()
    assert open_q["total"] == 1

    logs = client.get("/audit-logs", headers=headers).json()["items"]
    assert any(log["action"] == "quarantine_bulk_heal" for log in logs)


def test_batch_ingest_supports_json_array_csv_upload_and_jsonl(client: TestClient) -> None:
    """POST /ingest/batch processes JSON arrays, multipart CSV uploads, and raw JSONL."""
    headers = {"X-Tenant-ID": "batch_co", "X-Operator-Role": "ops_manager"}

    # 1. JSON array with 1 valid, 1 duplicate, 1 mutated conflict, 1 drifted quarantine
    json_batch = [
        {
            "idempotency_key": "batch-json-1",
            "device_id": "zebra-01",
            "site_code": "MUM-WH-01",
            "raw_notes": "First valid JSON batch row",
            "payload": {"sku": "SKU-1"},
        },
        {
            "idempotency_key": "batch-json-1",
            "device_id": "zebra-01",
            "site_code": "MUM-WH-01",
            "raw_notes": "First valid JSON batch row",
            "payload": {"sku": "SKU-1"},
        },
        {
            "idempotency_key": "batch-json-1",
            "device_id": "zebra-01",
            "site_code": "MUM-WH-01",
            "raw_notes": "Mutated payload conflict row",
            "payload": {"sku": "SKU-999"},
        },
        {
            "idempotency_key": "batch-json-bad",
            "device_id": "zebra-01",
            "raw_notes": "Missing site_code should quarantine",
        },
    ]
    res_json = client.post("/ingest/batch", headers=headers, json=json_batch)
    assert res_json.status_code == 200
    assert res_json.json() == {
        "total": 4,
        "ingested": 1,
        "duplicate_ignored": 1,
        "conflicts": 1,
        "quarantined": 1,
    }

    # 2. Multipart CSV file upload (1 valid CSV row, 1 missing site_code)
    csv_body = (
        "idempotency_key,device_id,site_code,raw_notes,payload\n"
        'csv-row-1,scanner-02,DEL-DC-01,Routine CSV pallet check,"{""sku"": ""SKU-400""}"\n'
        "csv-row-bad,scanner-02,,Missing site code in CSV,{}\n"
    )
    res_csv = client.post(
        "/ingest/batch",
        headers=headers,
        files={"file": ("legacy_export.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert res_csv.status_code == 200
    assert res_csv.json() == {
        "total": 2,
        "ingested": 1,
        "duplicate_ignored": 0,
        "conflicts": 0,
        "quarantined": 1,
    }

    # 3. Raw JSONL body
    jsonl_body = "\n".join(
        [
            json.dumps(
                {
                    "idempotency_key": "jsonl-row-1",
                    "device_id": "tc52-07",
                    "site_code": "BLR-ST-03",
                    "raw_notes": "JSONL conveyor motor inspection ok",
                    "payload": {"bay": 7},
                }
            ),
            json.dumps(
                {
                    "idempotency_key": "jsonl-row-bad",
                    "device_id": "tc52-07",
                    "raw_notes": "No site_code",
                }
            ),
        ]
    )
    res_jsonl = client.post(
        "/ingest/batch",
        headers={**headers, "Content-Type": "application/x-ndjson"},
        content=jsonl_body,
    )
    assert res_jsonl.status_code == 200
    assert res_jsonl.json() == {
        "total": 2,
        "ingested": 1,
        "duplicate_ignored": 0,
        "conflicts": 0,
        "quarantined": 1,
    }

    # Total tenant processed events = 1 (json) + 1 (csv) + 1 (jsonl) = 3
    events = client.get("/events", headers=headers).json()
    assert events["total"] == 3
