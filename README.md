# Field Ops & Legacy ERP Sync Copilot

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI 0.115.6](https://img.shields.io/badge/FastAPI-0.115.6-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL%2016%20%2B%20pgvector-SQLAlchemy%202.0-4169E1?logo=postgresql&logoColor=white)
![React 19 + TypeScript](https://img.shields.io/badge/React%2019%20%2B%20TypeScript-Vite%206%20%2B%20Vitest-61DAFB?logo=react&logoColor=black)
![CI: pytest + ruff](https://img.shields.io/badge/CI-pytest%20(30%2F30)%20%2B%20ruff-2ea44f)
![Golden Evals](https://img.shields.io/badge/Golden%20Evals-5%2F5%20Gates%20PASS-brightgreen)

**Repository:** [`aviR98/field-ops-sync-copilot`](https://github.com/aviR98/field-ops-sync-copilot)

**Field Ops & Legacy ERP Sync Copilot** is a production-hardened integration, AI extraction, and reconciliation middleware that bridges intermittent offline mobile field audits with rigid legacy enterprise ERPs. It enforces database-backed idempotency and dead-letter quarantine at the ingestion edge so zero telemetry is lost or double-written under cellular retries or upstream schema drift. Every unstructured technician note is deterministically scrubbed of PII prior to extraction, verified against verbatim evidence spans, and routed into tenant-isolated hybrid retrieval and a human-in-the-loop (HITL) review queue with immutable RBAC audit trails.

---

## End-to-End System Architecture

```mermaid
flowchart LR
    Edge["Mobile Field Clients & Legacy ERP Batches"] -->|"POST /ingest (X-Tenant-ID)"| Gateway["FastAPI Ingestion Gateway<br/>(Pydantic v2 + Idempotency Guard)"]

    Gateway -->|"Valid + New Key (200)"| EventsDB[("processed_events<br/>GET /events")]
    Gateway -->|"Repeat Key (200)"| Dedup["Idempotency Deduplication<br/>(duplicate_ignored)"]
    Gateway -->|"Schema Drift (202)"| DLQ[("quarantined_events<br/>GET /quarantine")]
    DLQ -->|"Patch & Replay (ops_manager / admin)"| Replay["POST /quarantine/{id}/replay"]
    Replay --> EventsDB

    EventsDB -->|"POST /events/{id}/extract"| PII["Pre-LLM PII Redactor<br/>([REDACTED_PHONE / EMAIL / PERSON])"]
    PII --> Extractor["Grounded Structured Extractor<br/>+ Verbatim Span Verifier"]
    Extractor -->|"Confidence >= 0.85 & <= ₹50k"| Auto["auto_approved"]
    Extractor -->|"Confidence < 0.85 or > ₹50k"| ReviewQueue["GET /review-queue<br/>(needs_review)"]

    EventsDB --> Search["Tenant-Isolated Hybrid Search<br/>(BM25 Lexical + Dense Cosine RRF)<br/>GET /search"]
    Auto --> Search
    ReviewQueue --> Search

    UI["React 19 + TypeScript Ops Console (frontend/)"] --> Search
    UI --> DLQ
    UI --> ReviewQueue
    UI -->|"RBAC Mutations"| AuditDB[("Immutable AuditLog<br/>GET /audit-logs")]
    Evals["50-Case Golden Eval Harness (evals/)"] -.->|"CI Quality Gates"| Extractor
```

---

## The 8 Real-World Forward Deployed Engineering (FDE) Problems Solved

| # | Real-World FDE Problem | Production Failure Mode | Architectural Solution | Key Code Artifacts |
| --- | --- | --- | --- | --- |
| 1 | **Dirty, Unreliable Edge Ingestion** | Flaky 4G mobile retries trigger duplicate ERP work orders; buggy clients reuse keys with mutated payloads; check-then-insert races fail under concurrency. | Client `idempotency_key` + SHA-256 `payload_hash` validated with Pydantic v2 (`200 duplicate_ignored` on identical retry, `409 Conflict` on mutated payload), plus `POST /ingest/batch` for JSON/JSONL/CSV. | [`app/api/ingest.py`](app/api/ingest.py), [`app/schemas.py`](app/schemas.py), [`app/models.py`](app/models.py) |
| 2 | **Schema Drift & Legacy ERP Sync** | Unpatched firmware or AS/400 connectors emit missing fields, empty keys, or stringified payloads that get dropped on `422`. | `AuditEvent.model_validate()` catches `ValidationError`, persists drifted payloads to `quarantined_events` (`HTTP 202`), and supports inline patch & replay plus rule-based `POST /quarantine/bulk-heal`. | [`app/api/quarantine.py`](app/api/quarantine.py), [`app/models.py`](app/models.py), [`tests/test_bulk_heal_and_batch.py`](tests/test_bulk_heal_and_batch.py) |
| 3 | **Unstructured Data Extraction & Grounding** | Unconstrained LLM JSON hallucinates SKUs, omits currency impact, or invents non-existent failure evidence. | Strict `ExtractedWorkOrder` schema + `verify_grounding()` checking every `evidence_span` verbatim in `redacted_notes`, downgrading ungrounded outputs `< 0.70`, with BYOM OpenAI/Ollama + offline fallback. | [`app/services/extractor.py`](app/services/extractor.py), [`tests/test_extraction.py`](tests/test_extraction.py) |
| 4 | **Hybrid Retrieval over Multi-Tenant Docs** | Pure vector search misses exact `SKU-XXXXX` / `site_code` tokens; naive vector stores risk cross-tenant leakage. | SQL `WHERE tenant_id = ?` pre-filtering + `pgvector` HNSW cosine & `tsvector` GIN on Postgres (BM25 + stored 128-dim cosine fallback on SQLite) fused via RRF (`k=60`). | [`app/services/hybrid_search.py`](app/services/hybrid_search.py), [`alembic/versions/0002_pgvector_and_erp_outbox.py`](alembic/versions/0002_pgvector_and_erp_outbox.py), [`tests/test_hybrid_search.py`](tests/test_hybrid_search.py) |
| 5 | **Silent AI Degradation & Evaluation** | Prompt, regex, or heuristic edits silently regress PII scrubbing, Hindi/English classification, or SKU extraction in production. | 50-example golden dataset (`evals/golden_dataset.jsonl`) + CI runner enforcing hard pass/fail gates and outputting JSON + Markdown reports. | [`evals/golden_dataset.jsonl`](evals/golden_dataset.jsonl), [`evals/run_evals.py`](evals/run_evals.py), [`tests/test_evals.py`](tests/test_evals.py) |
| 6 | **Human-in-the-Loop (HITL) & ERP Outbox** | High-value write-offs (`> ₹50,000`) need sign-off, and legacy ERP outages cause cascading retry storms. | Per-tenant configurable confidence/value router, 5-tab React Ops Console (with Bulk Auto-Heal, CSV/JSONL Upload & Workspace Settings), transactional `erp_sync_outbox`, and 3-failure `CircuitBreaker`. | [`frontend/src/App.tsx`](frontend/src/App.tsx), [`app/services/erp_sync.py`](app/services/erp_sync.py), [`app/api/tenants.py`](app/api/tenants.py) |
| 7 | **Enterprise Security, RBAC & PII Redaction** | Unverified headers can be spoofed; technician notes leak PII to LLMs/logs. | Pre-LLM `redact_pii()`, HS256/OIDC `Authorization: Bearer` JWT (`POST /auth/demo-login`), scoped `X-API-Key` (`fops_live_*`) auth, `require_roles` RBAC, and immutable `AuditLog`. | [`app/services/pii_redactor.py`](app/services/pii_redactor.py), [`app/security.py`](app/security.py), [`tests/test_auth_and_tenant_config.py`](tests/test_auth_and_tenant_config.py) |
| 8 | **Ambiguous Scoping & Production Operations** | Stakeholders lack clear trade-off framing, and on-call engineers lack index tuning, P95 debugging, or rollback playbooks. | Executive VP-ready scoping & trade-off memo plus production PostgreSQL indexing, latency triage, and backup/rollback runbook. | [`docs/SCOPING_MEMO.md`](docs/SCOPING_MEMO.md), [`docs/RUNBOOK.md`](docs/RUNBOOK.md) |

---

## Complete Tech Stack & Engineering Standards

| Layer | Technologies & Standards |
| --- | --- |
| **Backend & API** | Python 3.12+, FastAPI (`0.115.6`), Uvicorn (`0.34.0`), Pydantic v2 (`2.10.4`), `PyJWT` (`2.10.1`) Bearer Auth, Transactional ERP Outbox + `CircuitBreaker`, JSON Logging (`JsonFormatter`) |
| **Data & Persistence** | PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`, HNSW + GIN indexes), SQLite (zero-dependency local mode), SQLAlchemy 2.0 (`2.0.36`), `pgvector` (`0.3.6`), Alembic (`1.14.0`), `psycopg[binary]` (`3.2.3`) |
| **AI, Retrieval & Evals** | Pre-LLM Regex/Heuristic PII Redactor (`[REDACTED_PHONE]`, `[REDACTED_EMAIL]`, `[REDACTED_PERSON]`), OpenAI-compatible Structured Extractor + Offline Fallback, Hybrid `pgvector`/`tsvector` + BM25 RRF Search, 50-Case Golden Eval Harness |
| **Frontend Ops Console** | React `19.0.0`, TypeScript `5.7.2`, Vite `6.0.3`, Vitest `2.1.8` + React Testing Library (`frontend/`) |
| **Quality, CI & Tooling** | `pytest` (`8.3.4`), `httpx` (`0.28.1`), `ruff` (`0.8.4`), `Faker` (`33.1.0`), `Dockerfile` + `docker-compose.yml`, GitHub Actions CI (`backend`, `postgres-pgvector`, `frontend`), `Makefile`, [`AGENTS.md`](AGENTS.md) |

---

## Verified Benchmarks & Evaluation Metrics

### 1. Ingestion & Data Pipeline Benchmarks (Stratified Enterprise Datasets)

Generated with [`scripts/generate_enterprise_data.py`](scripts/generate_enterprise_data.py) across 25 retail/warehouse `site_code`s (`70%` clean audit logs, `15%` duplicate offline mobile retries, `10%` messy unstructured notes with SKUs/currency/PII, `5%` schema-drifted legacy ERP payloads) and replayed end-to-end against FastAPI + SQLAlchemy ACID persistence:

| Benchmark Run | Batch Size | Valid Ingested (`200`) | Duplicate Retries Caught (`200`) | Schema Drift Quarantined (`202`) | Elapsed Time | Throughput |
| --- | --- | --- | --- | --- | --- | --- |
| **1,000-Event DB Batch** | `1,000` events | `800` | **`150 / 150` (`100.00%`)** | **`50 / 50` (`100.00%`)** | `0.9224 s` | **`1,084.13 events/sec`** |
| **Full 10,000-Event DB Batch** | `10,000` events | `8,000` | **`1,500 / 1,500` (`100.00%`)** | **`500 / 500` (`100.00%`)** | `16.5048 s` | **`605.89 events/sec`** |

### 2. Golden-Dataset AI & Compliance Evaluation Gates (`evals/latest_eval_report.json`)

Executed via `make eval` across 50 tricky field-operations cases (mixed Hindi/English phrasing, multi-SKU notes, disguised PII, and high-value `> ₹50,000` incidents):

| Metric | Live Score | CI Quality Gate | Status |
| --- | --- | --- | --- |
| **PII Recall** | **`100.00%`** | `>= 98%` | **PASS** |
| **Category Accuracy** | **`100.00%`** | `>= 90%` | **PASS** |
| **Urgency Accuracy** | **`98.00%`** | `>= 90%` | **PASS** |
| **SKU Extraction F1** | **`100.00%`** | `>= 90%` | **PASS** |
| **Evidence Grounding Rate** | **`100.00%`** | `>= 95%` | **PASS** |
| **HITL Routing Accuracy** | **`100.00%`** | informational | **INFO** |
| **P95 Extraction Latency** | **`0.031 ms`** | — | **PASS** |

---

## Quickstart & Local Verification

### 1. Backend Setup & Run (`make run`)

```bash
# 1. Create and activate Python 3.12 virtual environment
python3.12 -m venv venv
source venv/bin/activate

# 2. Install backend dependencies
pip install -r requirements.txt
cp .env.example .env

# 3a. Local SQLite mode (zero-install default for rapid local testing)
echo "DATABASE_URL=sqlite:///./field_ops.db" > .env

# 3b. OR Full-Stack Docker Compose (Postgres 16 + Alembic + FastAPI on :8000 + React UI on :3000)
# docker compose up --build -d

# 4. Start FastAPI server on http://127.0.0.1:8000 (Swagger UI at /docs)
make run
```

### 2. Frontend Ops Control Plane & Demo Login Flow (`npm run dev`)

```bash
cd frontend
npm install
npm run dev   # starts Vite React UI on http://localhost:5173
```

**Demo Login Flow:** Opening the UI presents [`frontend/src/LoginGate.tsx`](frontend/src/LoginGate.tsx) with 1-click workspace presets (*Ops Manager — BLR Retail*, *Admin — Cold-Chain West*, *Field Technician*) plus custom email/tenant/role sign-in. Submitting calls `POST /auth/demo-login` (optionally gated by `DEMO_PASSCODE`), persists the signed HS256 Bearer JWT in `localStorage`, attaches `Authorization: Bearer <token>` on every API call, and unlocks **Live Telemetry & Search** (with CSV/JSONL batch upload), **Dead-Letter Quarantine** (with Bulk Auto-Heal rule bar), **HITL Review Queue**, **ERP Sync Outbox**, and **Workspace & API Keys**.

### 3. Self-Serve Single-VPS Production Deployment (`docker-compose.prod.yml`)

Deploy the complete stack behind Nginx (SPA + `/api/` reverse proxy) on any single Linux VM / VPS:

```bash
# 1. Start PostgreSQL 16 + pgvector, Alembic + FastAPI (JWT mode), and Nginx UI on port 80
export JWT_SECRET="$(openssl rand -hex 32)"
docker compose -f docker-compose.prod.yml up --build -d

# 2. (Optional) Protect the public Demo Login with a passcode
# DEMO_PASSCODE=my-team-passcode docker compose -f docker-compose.prod.yml up -d api
```

### 4. BYOM / Self-Hosted Ollama LLM Setup (Zero API Cost)

Run local Llama extraction alongside Postgres + FastAPI and switch any tenant's provider to `ollama` in **Workspace & API Keys** (`PUT /tenant/config`):

```bash
# Start production stack with the optional Ollama container profile
docker compose -f docker-compose.prod.yml --profile ollama up --build -d
docker exec -it field_ops_prod_ollama ollama pull llama3.2

# Or point a local uvicorn server to Ollama running on localhost:11434
export OLLAMA_BASE_URL=http://localhost:11434
export OLLAMA_MODEL=llama3.2
```

### 5. Tests, Golden Evals & 10k Data Generator

```bash
make check    # runs ./venv/bin/ruff check . and ./venv/bin/pytest -v (30/30 tests)
make ui-test  # runs Vitest + React Testing Library UI E2E suite in frontend/
make migrate  # applies Alembic migrations (alembic upgrade head)
make eval     # runs 50-case golden evaluation harness & enforces CI quality gates
make seed     # generates 10,000 dirty enterprise records -> data/enterprise_events_10k.jsonl
```

### 6. Core API Endpoints Reference

| Method | Endpoint | Auth / RBAC | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | Public | Service liveness check and UTC ISO timestamp |
| `POST` | `/auth/demo-login` | Public (`DEMO_PASSCODE` optional) | Issues 24h signed HS256 JWT for workspace login UI |
| `POST` | `/auth/token` | Dev mode only (`403` if `AUTH_MODE=jwt`) | Mints signed HS256 Bearer JWT for CLI testing |
| `GET` | `/metrics` | Tenant Context (JWT / API Key / Dev Headers) | Real-time tenant counts (processed, quarantine, HITL, PII scrubbed) |
| `POST` | `/ingest` | Tenant Context | Idempotent ingestion (`200 ingested` / `200 duplicate_ignored` / `202 quarantined` / `409 conflict`) |
| `POST` | `/ingest/batch` | Tenant Context | Batch ingest JSON list, raw JSONL, or multipart CSV upload with quarantine summary |
| `GET` | `/events` | Tenant Context | Paginated `processed_events` (`site_code`, `limit`, `offset`) |
| `GET` | `/events/export` | `ops_manager` \| `admin` | PII-redacted tenant export + immutable `data_export` audit log |
| `GET` | `/quarantine` | Tenant Context | Paginated `quarantined_events` (`status=quarantined` \| `replayed`) |
| `POST` | `/quarantine/{quarantine_id}/replay` | `ops_manager` \| `admin` | Validate patched payload, promote to `processed_events`, log `quarantine_replay` |
| `POST` | `/quarantine/bulk-heal` | `ops_manager` \| `admin` | Apply field renames + defaults across open tenant quarantine rows |
| `POST` | `/events/{event_id}/extract` | Tenant Context | Scrub PII, extract `ExtractedWorkOrder`, verify spans, apply tenant thresholds |
| `GET` | `/review-queue` | Tenant Context | Paginated `extracted_insights` (`needs_review`, `auto_approved`, `approved`, `rejected`, `all`) |
| `POST` | `/review-queue/{insight_id}/decision` | `ops_manager` \| `admin` | Approve/reject extracted insight + immutable `review_decision` audit log |
| `GET` | `/search` | Tenant Context | Tenant-isolated hybrid `pgvector`/BM25 + semantic RRF search (`q`, `site_code`, `limit`) |
| `GET` | `/tenant/config` | `ops_manager` \| `admin` | Read tenant confidence cutoff, INR threshold, LLM provider (`heuristic` \| `ollama` \| `openai`), webhook |
| `PUT` | `/tenant/config` | `ops_manager` \| `admin` | Update per-tenant AI routing thresholds, LLM provider, and ERP webhook URL |
| `GET` | `/tenant/api-keys` | `admin` | List tenant machine-to-machine `fops_live_*` API keys |
| `POST` | `/tenant/api-keys` | `admin` | Mint a scoped `X-API-Key` (plaintext returned once, SHA-256 stored) |
| `DELETE` | `/tenant/api-keys/{key_id}` | `admin` | Revoke an existing tenant API key (`X-API-Key` immediately returns `401`) |
| `GET` | `/erp-sync/outbox` | Tenant Context | Lists outbound legacy ERP sync jobs (`pending`, `synced`, `retry_scheduled`, `failed`) |
| `POST` | `/erp-sync/dispatch` | `ops_manager` \| `admin` | Flushes ERP outbox through `CircuitBreaker` & logs `erp_dispatch` |
| `GET` | `/erp-sync/circuit` | Public | Returns current legacy ERP circuit breaker state (`closed` \| `open` \| `half_open`) |
| `GET` | `/audit-logs` | `ops_manager` \| `admin` | Paginated immutable `audit_logs` (`action`, `limit`, `offset`) |

---

## Repository Structure & Architecture Docs

```text
.
├── .github/
│   ├── copilot-instructions.md      # Agentic coding standards (mirrored with AGENTS.md)
│   └── workflows/
│       └── ci.yml                   # GitHub Actions CI (ruff, pytest, Alembic, evals, Vite build)
├── alembic/
│   ├── env.py                       # Alembic environment (SQLite + PostgreSQL 16)
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial_schema.py
│       ├── 0002_pgvector_and_erp_outbox.py
│       └── 0003_tenant_config_and_payload_hash.py
├── app/
│   ├── __init__.py
│   ├── db.py                        # SQLAlchemy engine, SessionLocal, get_db & init_db
│   ├── logging_config.py            # Structured single-line JSON logger
│   ├── main.py                      # FastAPI app factory, CORS, 409 handler, routers & lifespan
│   ├── models.py                    # ProcessedEvent, QuarantinedEvent, ExtractedInsight, AuditLog, ErpSyncJob, TenantConfig, TenantApiKey
│   ├── schemas.py                   # Pydantic v2 boundary schemas & ORM serializers
│   ├── security.py                  # Bearer JWT / X-API-Key / Dev-Header RBAC & immutable audit logger
│   ├── api/
│   │   ├── __init__.py
│   │   ├── audit.py                 # GET /audit-logs
│   │   ├── auth.py                  # POST /auth/demo-login, POST /auth/token
│   │   ├── erp_sync.py              # GET /erp-sync/outbox, POST /erp-sync/dispatch, GET /erp-sync/circuit
│   │   ├── extraction.py            # POST /events/{id}/extract, GET /review-queue, decision
│   │   ├── ingest.py                # POST /ingest, POST /ingest/batch, GET /events, GET /events/export
│   │   ├── quarantine.py            # GET /quarantine, POST /quarantine/{id}/replay, POST /quarantine/bulk-heal
│   │   ├── search.py                # GET /search (hybrid pgvector/BM25 + semantic RRF)
│   │   ├── system.py                # GET /health, GET /metrics
│   │   └── tenants.py               # GET/PUT /tenant/config, GET/POST/DELETE /tenant/api-keys
│   └── services/
│       ├── erp_sync.py              # Transactional ERP outbox & CircuitBreaker dispatcher
│       ├── extractor.py             # Grounded ExtractedWorkOrder extraction (OpenAI/Ollama/Heuristic) + verifier
│       ├── hybrid_search.py         # Tenant-isolated pgvector/tsvector + BM25/cosine RRF search
│       └── pii_redactor.py          # Pre-LLM deterministic PII scrubber
├── docs/
│   ├── SCOPING_MEMO.md              # 1-page FDE architectural trade-off & rollout memo
│   └── RUNBOOK.md                   # PostgreSQL indexing, P95 latency triage & rollback runbook
├── evals/
│   ├── golden_dataset.jsonl         # 50 curated tricky field-ops test cases
│   ├── latest_eval_report.json      # Machine-readable CI evaluation report
│   ├── latest_eval_report.md        # Markdown summary of CI quality gates
│   └── run_evals.py                 # Evaluation runner enforcing pass/fail CI gates
├── frontend/
│   ├── Dockerfile                   # Multi-stage Node 22 build + Nginx static + /api/ proxy
│   ├── nginx.conf                   # SPA fallback + reverse proxy to FastAPI backend
│   ├── index.html
│   ├── package.json                 # React 19 + TypeScript + Vite 6 + Vitest
│   └── src/
│       ├── App.tsx                  # 5-tab Ops Control Plane (Telemetry, Quarantine, HITL, ERP Outbox, Workspace Settings)
│       ├── App.css
│       ├── App.test.tsx             # Vitest + React Testing Library E2E suite
│       ├── LoginGate.tsx            # 1-click Demo Workspace Login Gate
│       ├── api.ts                   # Typed FastAPI client with Bearer JWT & FormData batch upload
│       ├── formatters.ts            # Human-readable status, INR & timestamp formatters
│       ├── main.tsx
│       └── vite-env.d.ts
├── scripts/
│   ├── generate_enterprise_data.py  # 10k stratified dirty dataset generator + benchmark runner
│   └── seed_live_demo.py            # Interactive demo database seeder
├── tests/
│   ├── test_auth_and_erp.py         # JWT auth, PII boundary, pgvector dialect, ERP outbox & circuit breaker tests
│   ├── test_auth_and_tenant_config.py # 409 hash conflict, demo-login JWT, X-API-Key, tenant rules & Ollama tests
│   ├── test_bulk_heal_and_batch.py  # Rule-based bulk quarantine auto-healing & JSON/CSV/JSONL batch ingest tests
│   ├── test_evals.py                # Golden-dataset CI gate verification
│   ├── test_extraction.py           # PII scrubbing, grounding & > ₹50k routing tests
│   ├── test_hybrid_search.py        # RRF ranking, tenant isolation & RBAC audit log tests
│   ├── test_ingest.py               # Persistence, idempotency, quarantine, replay & /metrics tests
│   └── test_migrations.py           # Alembic upgrade/downgrade lifecycle test
├── .dockerignore
├── .env.example                     # Sample PostgreSQL 16 connection string
├── AGENTS.md                        # Repository engineering standards & Definition of Done
├── Dockerfile                       # FastAPI + Alembic production container image
├── Makefile                         # run, lint, test, migrate, seed, demo-seed, eval, ui-test, check
├── alembic.ini                      # Alembic migration configuration
├── docker-compose.yml               # Local full-stack Compose (pgvector Postgres 16 + FastAPI + React/Nginx)
├── docker-compose.prod.yml          # Single-VPS production Compose (pgvector + API + Nginx + optional Ollama)
├── pyproject.toml                   # Ruff & pytest configuration
├── requirements.txt                 # Pinned Python dependencies
└── README.md
```

- **Architecture & Trade-Off Memo:** [docs/SCOPING_MEMO.md](docs/SCOPING_MEMO.md)
- **Production Operations Runbook:** [docs/RUNBOOK.md](docs/RUNBOOK.md)
