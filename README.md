# Field Ops & Legacy ERP Sync Copilot

**Repository:** [`aviR98/field-ops-sync-copilot`](https://github.com/aviR98/field-ops-sync-copilot)

An enterprise-grade, tenant-isolated ingestion, PII-safe AI extraction, hybrid retrieval, and human-in-the-loop (HITL) control plane bridging offline-first mobile field operations with legacy ERP systems.

## Problem Statement

Field engineering and warehouse/retail audit teams operate in intermittent-connectivity environments where mobile devices queue and aggressively retry sync requests. Legacy ERPs lack idempotency guarantees, schema-drift quarantine, PII scrubbing before AI processing, and hybrid retrieval over unstructured notes—leading to duplicate work orders, lost telemetry, and high manual triage overhead.

**Field Ops & Legacy ERP Sync Copilot** delivers:
1. **Exactly-once durable ingestion** via `idempotency_key` deduplication (`processed_events` with DB `UNIQUE` constraint + race-safe `IntegrityError` handling).
2. **Zero-loss Dead-Letter Quarantine** (`quarantined_events`, `HTTP 202 Accepted`) with inline patch & replay (`POST /quarantine/{id}/replay`).
3. **Pre-LLM PII Redaction & Grounded Extraction** stripping phones, emails, and named person references before extraction, verifying verbatim `evidence_spans`, and routing low-confidence (`< 0.85`) or high-impact (`> ₹50,000`) records to HITL review.
4. **Tenant-Isolated Hybrid RAG & RBAC Audit Trail** fusing BM25 lexical + dense cosine similarity via Reciprocal Rank Fusion (`RRF`), strictly scoped by `X-Tenant-ID`, with role checks (`field_tech` | `ops_manager` | `admin`) and immutable `audit_logs`.
5. **Golden-Dataset CI Eval Harness (`evals/`)** and **Single-Screen React Ops Control Plane (`frontend/`)**.

## Architecture

```mermaid
flowchart LR
    Mobile["Offline Mobile Clients / Legacy ERP"] -->|"POST /ingest<br/>(X-Tenant-ID)"| API["FastAPI Gateway<br/>(Pydantic v2 + RBAC + JSON Logs)"]
    API -->|"Valid + New Key (200)"| PG[("PostgreSQL 16 / SQLite<br/>processed_events")]
    API -->|"Repeat Key (200)"| Dedup["Idempotency Guard<br/>(duplicate_ignored)"]
    API -->|"Schema Drift (202)"| DLQ[("quarantined_events")]
    DLQ -->|"ops_manager Patch & Replay"| API
    PG --> PII["Pre-LLM PII Redactor<br/>(Phones / Emails / Names)"]
    PII --> Ext["Grounded Extractor + Verifier<br/>(Confidence & > ₹50k Router)"]
    Ext -->|"auto_approved / needs_review"| Insights[("extracted_insights")]
    PG --> Search["Hybrid Search<br/>(BM25 + Dense Cosine + RRF)"]
    Insights --> Search
    Insights --> UI["React Ops Console<br/>(Telemetry / Quarantine / HITL)"]
    UI -->|"AuditLog"| Audit[("audit_logs")]
```

## Documentation

- [Technical Scoping & Trade-Off Memo](docs/SCOPING_MEMO.md)
- [Production Operations Runbook](docs/RUNBOOK.md)
- [AI Coding Standards & Definition of Done](AGENTS.md)

## Quickstart

### 1. Backend API (SQLite or PostgreSQL 16)

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Option A: Use local SQLite immediately
echo "DATABASE_URL=sqlite:///./field_ops.db" > .env

# Option B: Use PostgreSQL 16 (requires Docker)
# docker compose up -d

make check   # ruff lint + pytest suite
make eval    # 50-example golden-dataset CI quality gates
make run     # starts FastAPI on http://127.0.0.1:8000 (Swagger at /docs)
```

### 2. Operator Control Plane (`frontend/`)

```bash
cd frontend
npm install
npm run dev   # starts Vite React UI on http://localhost:5173
```

## Live Evaluation & 10,000-Record Benchmark Metrics

### Golden-Dataset CI Evaluation (`make eval`, 50 Curated Examples)

| Metric | Score | CI Gate | Status |
| --- | --- | --- | --- |
| **PII Recall** | **100.00%** | `>= 98%` | **PASS** |
| **Category Accuracy** | **100.00%** | `>= 90%` | **PASS** |
| **Urgency Accuracy** | **98.00%** | `>= 90%` | **PASS** |
| **SKU Extraction F1** | **100.00%** | `>= 90%` | **PASS** |
| **Evidence Grounding Rate** | **100.00%** | `>= 95%` | **PASS** |
| **HITL Routing Accuracy** | **100.00%** | info | **INFO** |
| **P95 Extraction Latency** | **0.031 ms** | — | — |

### Full 10,000-Record Dirty Enterprise Benchmark

Measured in-process via `./venv/bin/python scripts/generate_enterprise_data.py --count 10000 --benchmark --benchmark-size 10000` across all **10,000** generated events (`70%` clean, `15%` duplicate retries, `10%` messy notes with SKUs/currency/PII, `5%` schema-drifted legacy payloads):

| Metric | Result | Notes |
| --- | --- | --- |
| **Batch Size** | **10,000 events** | Across 25 retail/warehouse `site_code`s |
| **Throughput** | **605.89 events/sec** | Full 10,000 ACID DB requests completed in `16.5048 s` |
| **New Events Persisted** | **8,000 (`HTTP 200`)** | Stored in `processed_events` (`7,000` clean + `1,000` messy) |
| **Duplicate Catch Rate** | **100.00% (`1,500/1,500`)** | Offline retries returned `200 duplicate_ignored` without double-write |
| **Quarantine Catch Rate** | **100.00% (`500/500`)** | Schema-drifted legacy payloads captured in `quarantined_events` (`HTTP 202`) |
