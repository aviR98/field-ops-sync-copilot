# Field Ops & Legacy ERP Sync Copilot

**Repository:** [`aviR98/field-ops-sync-copilot`](https://github.com/aviR98/field-ops-sync-copilot)

An idempotent ingestion, AI extraction, and reconciliation middleware that reliably bridges offline-first mobile field operations with legacy ERP systems.

## Problem Statement

Field engineering and warehouse/retail audit teams operate in intermittent-connectivity environments where mobile devices queue and aggressively retry sync requests. Legacy ERPs typically lack idempotency guarantees, strict schema validation, and native handling for unstructured operator notes—causing duplicate work orders, silent data corruption, and manual reconciliation backlogs.

**Field Ops & Legacy ERP Sync Copilot** sits at the boundary between field devices and legacy ERPs to guarantee:
1. **Exactly-once durable ingestion** via `idempotency_key` deduplication backed by PostgreSQL (`processed_events`).
2. **Zero-loss Dead-Letter Quarantine** via Pydantic v2 validation: schema-drifted or corrupted legacy ERP payloads are routed to `quarantined_events` (`HTTP 202 Accepted`) instead of failing silently or dropping telemetry.
3. **Quarantine Inspection & Replay** (`GET /quarantine`, `POST /quarantine/{id}/replay`) so operators can patch drifted payloads and promote them safely into `processed_events`.
4. **Structured AI extraction & PII redaction** with golden-dataset regression evals (`evals/` — next milestone).

## Architecture

```mermaid
flowchart LR
    Mobile["Offline Mobile Clients<br/>(Zebra / iPad / Legacy ERP)"] -->|"POST /ingest<br/>(Raw JSON)"| API["FastAPI Ingestion Gateway<br/>(Pydantic v2 + JSON Logs)"]
    API -->|"Valid + New Key"| PG[("PostgreSQL 16<br/>processed_events")]
    API -->|"Valid + Repeat Key"| Dedup["Idempotency Guard<br/>(200 duplicate_ignored)"]
    API -->|"Schema Drift (ValidationError)"| DLQ[("PostgreSQL 16<br/>quarantined_events (202)")]
    DLQ -->|"Patch & Replay"| Replay["POST /quarantine/{id}/replay"]
    Replay --> PG
    PG --> Extract["AI Extraction + PII Redaction<br/>(& evals/ Golden Harness)"]
    Extract --> ERP["Legacy ERP Sync Adapter"]
```

## Project Structure

```text
.
├── .github/
│   └── copilot-instructions.md      # Agentic coding standards (mirrored with AGENTS.md)
├── app/
│   ├── __init__.py
│   ├── db.py                        # SQLAlchemy engine, SessionLocal, get_db & init_db
│   ├── models.py                    # ProcessedEvent & QuarantinedEvent ORM models
│   ├── main.py                      # FastAPI endpoints (/health, /ingest, /events, /quarantine)
│   ├── api/                         # Route handlers (planned modular split)
│   └── services/                    # Extraction, PII redaction & ERP sync services (planned)
├── evals/                           # Golden-dataset evaluation harness (planned)
├── scripts/
│   └── generate_enterprise_data.py  # 10k synthetic dirty enterprise dataset + DB benchmark
├── tests/
│   └── test_ingest.py               # FastAPI + SQLAlchemy integration test suite
├── .env.example                     # Sample PostgreSQL connection string
├── AGENTS.md                        # AI coding instructions & Definition of Done
├── Makefile                         # Developer automation (run, lint, test, seed, check)
├── docker-compose.yml               # Local PostgreSQL 16 service
├── pyproject.toml                   # Ruff & pytest configuration
├── requirements.txt
└── README.md
```

## Quickstart

```bash
# 1. Create and activate a Python 3.12 virtual environment
python3.12 -m venv venv
source venv/bin/activate

# 2. Install dependencies & configure environment
pip install -r requirements.txt
cp .env.example .env

# 3. Start PostgreSQL 16 via Docker Compose
docker compose up -d

# 4. Generate the 10,000-record dirty enterprise dataset (data/enterprise_events_10k.jsonl)
make seed

# 5. Run lint (ruff) and integration tests (pytest)
make check

# 6. Start the local API server
make run
```

### API Endpoints

- `GET /health` — Service liveness and UTC timestamp.
- `POST /ingest` — Accepts raw JSON; persists valid new events (`200 ingested`), deduplicates offline retries (`200 duplicate_ignored`), and routes schema-drifted payloads to dead-letter quarantine (`202 quarantined`).
- `GET /events?site_code=BLR-WH-01&limit=50&offset=0` — Paginated list of persisted `processed_events`.
- `GET /quarantine?status=quarantined&limit=50&offset=0` — Paginated list of `quarantined_events`.
- `POST /quarantine/{quarantine_id}/replay` — Validates a patched payload, promotes it to `processed_events`, and marks the quarantine record `"replayed"`.

## Live Benchmark Metrics

Measured in-process via `./venv/bin/python scripts/generate_enterprise_data.py --count 10000 --benchmark` against SQLAlchemy ACID persistence on a **1,000-event stratified batch** (70% clean audit logs, 15% duplicate offline retries, 10% messy unstructured notes with SKUs/currency/PII, 5% schema-drifted legacy ERP payloads):

| Metric | Result | Notes |
| --- | --- | --- |
| **Throughput** | **1,084.13 events/sec** | `1,000` transactional DB requests in `0.9224 s` |
| **New Events Persisted** | **800 (`HTTP 200`)** | Written to `processed_events` (`700` clean + `100` messy) |
| **Duplicate Catch Rate** | **100.00% (`150/150`)** | Offline mobile retries returned `200 duplicate_ignored` without double-write |
| **Quarantine Catch Rate** | **100.00% (`50/50`)** | Corrupted / schema-drifted legacy rows persisted to `quarantined_events` (`HTTP 202`) |
| **Dataset Footprint** | **10,000 events** | Across 25 retail/warehouse `site_code`s (`BLR-WH-01`, `MUM-ST-14`, etc.) |
