# Field Ops & Legacy ERP Sync Copilot

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI 0.168.0](https://img.shields.io/badge/FastAPI-0.168.0-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16 + pgvector + RLS](https://img.shields.io/badge/PostgreSQL%2016%20%2B%20pgvector-RLS%20%2B%20SQLAlchemy%202.0-4169E1?logo=postgresql&logoColor=white)
![React 19 + TypeScript](https://img.shields.io/badge/React%2019%20%2B%20TypeScript-Vite%208%20%2B%20Vitest%205-61DAFB?logo=react&logoColor=black)
![CI: pytest + ruff](https://img.shields.io/badge/CI-pytest%20(42%2F42)%20%2B%20ruff%20S-2ea44f)
![Security Audit CI](https://img.shields.io/badge/Security%20Audit-Bandit%20%2B%20pip--audit%20%2B%20Trivy%20%2B%20npm-1f6feb)
![Golden Evals](https://img.shields.io/badge/Golden%20Evals-5%2F5%20Gates%20PASS-brightgreen)

**Repository:** [`aviR98/field-ops-sync-copilot`](https://github.com/aviR98/field-ops-sync-copilot)

**Field Ops & Legacy ERP Sync Copilot** is an enterprise-hardened integration, AI extraction, and reconciliation middleware that bridges intermittent offline mobile field audits with rigid legacy enterprise ERPs. It enforces tenant-scoped database idempotency, dead-letter quarantine, and PostgreSQL Row-Level Security (RLS) so zero telemetry is lost, leaked cross-tenant, or double-written under cellular retries or upstream schema drift. Every unstructured technician note is scrubbed of PII, secrets, cards, and IPs prior to extraction, verified against verbatim evidence spans, and routed into tenant-isolated hybrid retrieval, HITL review, and SSRF-guarded HMAC-signed ERP webhooks.

---

## End-to-End System Architecture

```mermaid
flowchart LR
    %% External Clients
    Edge["Mobile Field Clients &<br/>Legacy ERP Batches"]
    UI["React 19 + TypeScript<br/>Ops Console (frontend/)"]

    %% Perimeter & Gateway
    Edge -->|"HTTPS (JWT / OIDC / X-API-Key)"| Proxy["Caddy TLS Proxy (:443)<br/>+ Hardened Nginx (:8080)"]
    UI -->|"HTTPS (Bearer JWT + CSP)"| Proxy
    Proxy --> Gateway["FastAPI Security & Ingestion Gateway<br/>(Body Caps, Rate Limiter, RBAC, Pydantic v2)"]

    %% Shared Distributed State
    Gateway <-->|"Rate Limits &<br/>Circuit State"| DistState[("Distributed State<br/>(Redis RESP2 / Postgres)")]

    %% Ingestion & DLQ Paths
    Gateway -->|"Valid + New Key (200)"| EventsDB[("processed_events + Postgres RLS<br/>(Redacted Search View)")]
    Gateway -->|"Repeat Key (200 / 409)"| Dedup["Tenant Idempotency Guard<br/>(duplicate_ignored / payload_hash 409)"]
    Gateway -->|"Schema Drift (202)"| DLQ[("quarantined_events<br/>(Dead-Letter Queue)")]
    DLQ -->|"Patch / Bulk Heal (SAVEPOINT)"| Replay["Atomic Replay Transaction<br/>POST /quarantine/replay"]
    Replay --> EventsDB

    %% Search & Audit
    Gateway <-->|"GET /search (RRF k=60)"| Search["Tenant-Isolated Hybrid Search<br/>(pgvector HNSW + GIN / BM25)"]
    EventsDB --> Search
    Gateway -->|"RBAC Mutations, Logins & Revocations"| AuditDB[("Immutable AuditLog +<br/>RevokedTokens (jti)")]

    %% Extraction, PII & HITL Routing
    EventsDB -->|"POST /events/{id}/extract"| PII["Pre-LLM PII & Secret Redactor<br/>(PHONE, EMAIL, GOV_ID, CARD, IP, SECRET, PERSON)"]
    PII --> Extractor["Grounded Structured Extractor<br/>(OpenAI / Ollama / Heuristic + Span Verifier)"]

    Extractor -->|"Confidence >= cutoff & <= ₹50k"| Outbox[("Transactional ERP Outbox<br/>(SSRF Guard + HMAC-SHA256)")]
    Extractor -->|"Low Confidence / High Value / Injection"| ReviewQueue["HITL Review Queue<br/>(needs_review)"]
    ReviewQueue -.->|"Critical / > ₹50k"| Alerts["Slack / Teams<br/>Block Kit Alerts"]
    ReviewQueue -->|"Approved"| Outbox
    ReviewQueue -->|"Rejected"| Rejected["Terminal: Rejected<br/>(Audit Logged)"]

    %% Outbound Delivery
    Outbox <--> DistState
    Outbox -->|"CircuitBreaker Protected"| Sinks["Downstream Sinks<br/>(Legacy ERP Webhook / Postgres Upsert)"]

    %% CI/CD Governance
    subgraph CI ["Offline CI/CD Quality Gate"]
        Evals["50-Case Golden Eval Harness<br/>(evals/run_evals.py)"]
    end
    Evals -.->|"Blocks Deploy on Regression"| Extractor
```

---

## The 8 Real-World Forward Deployed Engineering (FDE) Problems Solved

| # | Real-World FDE Problem | Production Failure Mode | Architectural Solution | Key Code Artifacts |
| --- | --- | --- | --- | --- |
| 1 | **Dirty, Unreliable Edge Ingestion** | Flaky 4G mobile retries trigger duplicate ERP work orders; colliding keys leak tenant state (`409` oracle); huge payloads cause OOM/disk DoS. | Composite `(tenant_id, idempotency_key)` + SHA-256 `payload_hash` (`200` / `409`), `BodySizeLimitMiddleware` (`128 KB` / `1 MB`), JSON depth caps, and bounded `POST /ingest/batch`. | [`app/api/ingest.py`](app/api/ingest.py), [`app/main.py`](app/main.py), [`app/schemas.py`](app/schemas.py), [`app/models.py`](app/models.py) |
| 2 | **Schema Drift & Legacy ERP Sync** | Unpatched firmware or AS/400 connectors emit missing fields or stringified payloads that get dropped on `422` or partially committed on replay. | `AuditEvent.model_validate()` captures drifted rows into `quarantined_events` (`HTTP 202`, bounded to `32 KB`), with atomic single/bulk replay (`SAVEPOINT`s) and rule-based `POST /quarantine/bulk-heal`. | [`app/api/quarantine.py`](app/api/quarantine.py), [`tests/test_bulk_heal_and_batch.py`](tests/test_bulk_heal_and_batch.py) |
| 3 | **Unstructured Data Extraction & Grounding** | Unconstrained LLM JSON hallucinates SKUs, leaks PII, falls prey to prompt injection in notes, or omits financial impact. | Strict `ExtractedWorkOrder` schema, `<field_notes>` delimiters, `4000`-char cap, injection-cue HITL escalation, verbatim `evidence_spans` verification, and tenant-locked OpenAI/Ollama/Heuristic routing. | [`app/services/extractor.py`](app/services/extractor.py), [`tests/test_extraction.py`](tests/test_extraction.py) |
| 4 | **Hybrid Retrieval over Multi-Tenant Docs** | Pure vector search misses exact `SKU-XXXXX` / `site_code` tokens; naive vector stores risk cross-tenant leakage or table-scan DoS. | Postgres `pgvector` HNSW cosine + `tsvector` GIN (`coalesce(redacted_notes, raw_notes)`) & bounded SQLite BM25+cosine RRF (`k=60`), backed by SQL `tenant_id` filtering + Postgres RLS. | [`app/services/hybrid_search.py`](app/services/hybrid_search.py), [`alembic/versions/0002_pgvector_and_erp_outbox.py`](alembic/versions/0002_pgvector_and_erp_outbox.py), [`tests/test_hybrid_search.py`](tests/test_hybrid_search.py) |
| 5 | **Silent AI Degradation & Evaluation** | Prompt, regex, or heuristic edits silently regress PII scrubbing, Hindi/English classification, or SKU extraction in production. | 50-example golden dataset (`evals/golden_dataset.jsonl`) + CI runner enforcing hard pass/fail gates and outputting JSON + Markdown reports. | [`evals/golden_dataset.jsonl`](evals/golden_dataset.jsonl), [`evals/run_evals.py`](evals/run_evals.py), [`tests/test_evals.py`](tests/test_evals.py) |
| 6 | **Human-in-the-Loop (HITL) & ERP Outbox** | High-value write-offs (`> ₹50,000`) need sign-off; ERP webhooks create SSRF/forgery risks and shared outages stall unrelated tenants. | Per-tenant confidence/value router, 5-tab React Console, SSRF DNS/IP guard (`app/url_guard.py`), HMAC `X-Webhook-Signature`, CSV formula neutralization, and distributed per-tenant circuit breakers. | [`app/url_guard.py`](app/url_guard.py), [`app/services/erp_sync.py`](app/services/erp_sync.py), [`app/services/distributed_state.py`](app/services/distributed_state.py), [`frontend/src/App.tsx`](frontend/src/App.tsx) |
| 7 | **Enterprise Security, Auth, RLS & PII** | Weak dev defaults, unrevoked JWTs, cross-tenant queries, and leaked secrets/cards/names in notes or logs threaten compliance. | Fail-closed `APP_ENV=production` JWT mode, OIDC/JWKS (`PyJWKClient`) + PBKDF2 password login + `jti` revocation (`POST /auth/logout`), expiring `X-API-Key`, Postgres RLS (`app.current_tenant`), and expanded PII scrubbing. | [`app/security.py`](app/security.py), [`app/services/pii_redactor.py`](app/services/pii_redactor.py), [`alembic/versions/0005_enterprise_security.py`](alembic/versions/0005_enterprise_security.py), [`tests/test_security_hardening.py`](tests/test_security_hardening.py) |
| 8 | **Ambiguous Scoping, TLS & Operations CI** | Manual security reviews drift over time, containers run as root without TLS, and operators lack index/rollback playbooks. | Caddy automatic HTTPS (`Caddyfile`), non-root containers + `cap_drop: [ALL]`, VP Scoping Memo + Runbook, and automated **Security Audit CI** (`ruff -S`, `bandit`, `pip-audit`, `npm audit`, Trivy). | [`.github/workflows/security-audit.yml`](.github/workflows/security-audit.yml), [`Caddyfile`](Caddyfile), [`docs/SCOPING_MEMO.md`](docs/SCOPING_MEMO.md), [`docs/RUNBOOK.md`](docs/RUNBOOK.md) |

---

## Complete Tech Stack & Engineering Standards

| Layer | Technologies & Standards |
| --- | --- |
| **Backend & Security** | Python 3.12+, FastAPI (`0.168.0`), Uvicorn (`0.56.0`), Pydantic v2 (`2.14.4`), `PyJWT` (`2.15.1`, HS256 + OIDC/JWKS + `jti` revocation), PBKDF2-HMAC-SHA256 user auth, SSRF URL guard + HMAC webhooks, ASGI body-size & security-header middleware, JSON logging (`JsonFormatter`) |
| **Data, RLS & Distributed State** | PostgreSQL 16 + `pgvector` (HNSW, GIN, Row-Level Security `tenant_isolation`), SQLite (local mode), SQLAlchemy 2.0 (`2.0.36`), Alembic (`1.14.0`, 7 migrations), `psycopg[binary]` (`3.2.3`), Redis RESP2 / PostgreSQL shared rate-limit & circuit-breaker backend |
| **AI, Retrieval & Evals** | Pre-LLM PII/Secret Redactor (`PHONE`, `EMAIL`, `GOV_ID`, `CARD` Luhn, `IP`, `SECRET`, `PERSON`), OpenAI/Ollama/Heuristic Structured Extractor + Prompt-Injection & Verbatim Span Verifier, Hybrid `pgvector`/BM25 RRF Search, 50-Case Golden Eval Harness |
| **Frontend Ops Console** | React `19.0.0`, TypeScript `5.7.2`, Vite `8.4.2`, Vitest `5.1.2` + React Testing Library (`frontend/`), `sessionStorage` + `/auth/logout` revocation, hardened Nginx (`listen 8080`, CSP, non-root `USER nginx`) |
| **Quality, CI & DevSecOps** | `pytest` (`9.2.0`), `ruff` (`0.8.4` with `E,F,I,W,S` Bandit rules), `bandit`, `pip-audit`, `npm audit`, Trivy (`v0.36.0` pinned by SHA), Caddy `2.8-alpine` TLS proxy, `Dockerfile` (non-root + `requirements-prod.txt`), GitHub Actions CI + [`AGENTS.md`](AGENTS.md) |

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
| **P95 Extraction Latency** | **`0.047 ms`** | — | **PASS** |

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

# 3b. OR Full-Stack Docker Compose (loopback Postgres 16 + FastAPI on :8000 + React/Nginx on :3000)
# docker compose up --build -d

# 4. Start FastAPI server on http://127.0.0.1:8000 (Swagger UI at /docs)
make run
```

### 2. Frontend Ops Control Plane & Auth Flows (`npm run dev`)

```bash
cd frontend
npm install
npm run dev   # starts Vite React UI on http://localhost:5173
```

**Auth & Session Flow:** [`frontend/src/LoginGate.tsx`](frontend/src/LoginGate.tsx) supports both **Operator Password Login** (`POST /auth/login` verified with PBKDF2 against `operator_users`) and **1-Click Demo Workspaces** (`POST /auth/demo-login`, explicitly gated in strict JWT mode via `ENABLE_DEMO_LOGIN=true` + `DEMO_PASSCODE`). Sessions are held in `sessionStorage` with `Authorization: Bearer <token>`, and clicking **Sign Out** invokes `POST /auth/logout` to revoke the token's `jti` server-side immediately.

### 3. Production Deployment with Caddy TLS & Fail-Closed Security (`docker-compose.prod.yml`)

```bash
# Set mandatory secrets (Compose fails closed if POSTGRES_PASSWORD or JWT_SECRET is missing)
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export JWT_SECRET="$(openssl rand -hex 32)"
export SITE_ADDRESS="ops.yourdomain.com"   # omit or keep ":80" for plain local HTTP

# Runs Postgres 16 + pgvector (RLS enabled), one-shot Alembic migrate, FastAPI (JWT mode),
# non-root Nginx frontend, and Caddy TLS reverse proxy (:80 / :443)
docker compose -f docker-compose.prod.yml up --build -d

# Optional: enable passcode-protected demo login or OIDC SSO via .env
# ENABLE_DEMO_LOGIN=true DEMO_PASSCODE=my-team-passcode
# OIDC_JWKS_URL=https://idp.example.com/.well-known/jwks.json
```

### 4. BYOM / Self-Hosted Ollama LLM Setup (Zero API Cost)

Run local Llama extraction alongside Postgres + FastAPI and switch any tenant's provider to `ollama` in **Workspace & API Keys** (`PUT /tenant/config`):

```bash
# Start production stack with the optional Ollama container profile (bound to 127.0.0.1:11434)
docker compose -f docker-compose.prod.yml --profile ollama up --build -d
docker exec -it field_ops_prod_ollama ollama pull llama3.2

# Or point a local uvicorn server to Ollama running on localhost:11434
export OLLAMA_BASE_URL=http://localhost:11434
export OLLAMA_MODEL=llama3.2
```

### 5. Tests, Security Scans, Golden Evals & 10k Data Generator

```bash
make check     # runs ./venv/bin/ruff check . (with Bandit S rules) and ./venv/bin/pytest -v (42/42 tests)
make security  # runs ./venv/bin/ruff check --select S . and tests/test_security_hardening.py
make ui-test   # runs Vitest + React Testing Library UI E2E suite in frontend/
make migrate   # applies Alembic migrations (alembic upgrade head)
make eval      # runs 50-case golden evaluation harness & enforces CI quality gates
make seed      # generates 10,000 dirty enterprise records -> data/enterprise_events_10k.jsonl
```

### 6. Core API Endpoints Reference

| Method | Endpoint | Auth / RBAC | Purpose |
| --- | --- | --- | --- |
| `GET` | `/health` | Public | Service liveness check and UTC ISO timestamp |
| `POST` | `/auth/login` | Public (rate-limited) | Authenticates `OperatorUser` via PBKDF2 password check & issues 1h JWT |
| `POST` | `/auth/logout` | Authenticated Caller | Immediately revokes active JWT `jti` in `revoked_tokens` & writes audit log |
| `POST` | `/auth/revoke` | `admin` | Revokes any tenant JWT `jti` immediately |
| `POST` | `/auth/demo-login` | Gated (`ENABLE_DEMO_LOGIN=true` + `DEMO_PASSCODE` in JWT mode) | Issues 1h signed HS256 JWT for workspace demo UI |
| `POST` | `/auth/token` | Dev mode only (`403` if `AUTH_MODE=jwt`) | Mints signed 1h HS256 Bearer JWT for local CLI testing |
| `GET` | `/metrics` | Tenant Context (JWT / OIDC / API Key / Dev Headers) | Real-time tenant counts (processed, quarantine, HITL, PII scrubbed) |
| `POST` | `/ingest` | Tenant Context (rate-limited, `128 KB` cap) | Idempotent ingestion (`200 ingested` / `200 duplicate_ignored` / `202 quarantined` / `409 conflict`) |
| `POST` | `/ingest/batch` | `ops_manager` \| `admin` (`1 MB` / `500` rows cap) | Batch ingest JSON list, raw JSONL, or multipart CSV upload with quarantine summary |
| `GET` | `/events` | Tenant Context (`field_tech` receives PII-scrubbed rows) | Paginated `processed_events` (`site_code`, `limit`, `offset`) |
| `GET` | `/events/export` | `ops_manager` \| `admin` | PII-redacted export (both `raw_notes` & `payload`) + `data_export` audit log |
| `GET` | `/quarantine` | `ops_manager` \| `admin` | Paginated `quarantined_events` (`status=quarantined` \| `replayed`) |
| `POST` | `/quarantine/{quarantine_id}/replay` | `ops_manager` \| `admin` | Atomic validate + promote to `processed_events` + `quarantine_replay` audit log |
| `POST` | `/quarantine/bulk-heal` | `ops_manager` \| `admin` | Transactional bulk field renames + defaults across open tenant quarantine rows |
| `POST` | `/events/{event_id}/extract` | Tenant Context (`force=true` requires `ops_manager` \| `admin`) | Scrub PII, extract `ExtractedWorkOrder`, verify spans, apply tenant thresholds |
| `GET` | `/review-queue` | Tenant Context | Paginated `extracted_insights` (`needs_review`, `auto_approved`, `approved`, `rejected`, `all`) |
| `POST` | `/review-queue/{insight_id}/decision` | `ops_manager` \| `admin` | Approve/reject extracted insight + immutable `review_decision` audit log |
| `GET` | `/search` | Tenant Context (rate-limited) | Tenant-isolated hybrid `pgvector`/BM25 + semantic RRF search (`q`, `site_code`, `limit`) |
| `GET` / `PUT` | `/tenant/config` | `ops_manager` \| `admin` | Read/update confidence cutoff, INR threshold, LLM provider, sink type (`webhook` \| `postgres_upsert`), quota & alerts |
| `POST` | `/tenant/config/rotate-signing-secret` | `ops_manager` \| `admin` | Rotate per-tenant HMAC-SHA256 `X-FieldOps-Signature` webhook signing secret |
| `GET` / `PUT` | `/tenant/schemas` | `get_operator_context` / `ops_manager`+`admin` | List & switch active vertical schema (`warehouse_shrinkage`, `field_maintenance`, `logistics_pod_exception`) |
| `GET` | `/tenant/usage` | Authenticated Caller | Monthly usage counters (`events_ingested`, `events_quarantined`, `ai_extractions`, `erp_dispatches`, `utilization_pct`) |
| `POST` | `/tenant/test-alert` | `ops_manager` \| `admin` | Fire a test Slack/Teams Block Kit HITL escalation message |
| `GET` / `POST` | `/tenant/users` | `admin` | Provision & list password-authenticated tenant `OperatorUser` accounts |
| `GET` / `POST` / `DELETE` | `/tenant/api-keys` | `admin` | List, create (max 25 active, optional expiry), and revoke `X-API-Key` credentials |
| `GET` | `/erp-sync/outbox` | `ops_manager` \| `admin` | Lists outbound legacy ERP sync jobs (`pending`, `synced`, `retry_scheduled`, `failed`) |
| `POST` | `/erp-sync/dispatch` | `ops_manager` \| `admin` | Flushes ERP outbox through tenant-isolated `CircuitBreaker` + HMAC webhook signing |
| `GET` | `/erp-sync/circuit` | `ops_manager` \| `admin` | Returns tenant-scoped ERP circuit breaker state (`closed` \| `open` \| `half_open`) |
| `GET` | `/audit-logs` | `ops_manager` \| `admin` | Paginated immutable `audit_logs` (`action`, `limit`, `offset`) |

---

## Engineering & Repository Standards Followed

All contributions in this repository adhere to the rules in [`AGENTS.md`](AGENTS.md), [`.github/copilot-instructions.md`](.github/copilot-instructions.md), and automated verification gates:

1. **Strict Typing & Boundary Validation:**
   - **Python 3.12+** with full static type annotations across all routers, services, schemas, and tests (`from collections.abc`, `Literal`, typed SQLAlchemy 2.0 ORM mappings).
   - **Pydantic v2 Boundary Enforcement:** Strict schema validation (`422` / `413`), JSON nesting depth (`<= 6`) and node (`<= 200`) limits, and SQL identifier allowlisting at every API, outbox, and storage boundary.
   - **TypeScript Strictness:** Zero-error `tsc --noEmit` checking and typed API clients in [`frontend/src/api.ts`](frontend/src/api.ts).
2. **Idempotency, Consistency & Quota Protection:**
   - All write/replay endpoints require `idempotency_key` deduplication paired with canonical SHA-256 `payload_hash` conflict checking (`200 duplicate_ignored` on identical retries, `409 Conflict` on mutated payloads).
   - Malformed upstream payloads never fail silently; they enter bounded Dead-Letter Quarantine (`202 Accepted`) with `SAVEPOINT`-isolated atomic replay.
   - Monthly tenant quotas (`monthly_event_quota`) are enforced server-side (`429 Too Many Requests` on excess new writes/quarantines) while preserving safe offline idempotent retries.
3. **Enterprise Security, Privacy & Outbox Hardening:**
   - **Fail-Closed Auth & Secret Handling:** Mandatory strong `JWT_SECRET` in `production`, OIDC/JWKS (`PyJWKClient`), PBKDF2 password auth, `jti` token revocation (`/auth/logout`), SHA-256 hashed `X-API-Key` tokens, masked `webhook_signing_secret` / DSNs on config reads (`reveal-once` on creation/rotation), and unique per-row random secret backfills in Alembic migrations.
   - **SSRF & Injection Controls:** Outbound webhook and Postgres sink validation blocks private/loopback/metadata IPs, gates SQLite sinks strictly behind non-production `ALLOW_SQLITE_SINK=true`, signs webhooks with per-tenant `HMAC-SHA256` precedence, neutralizes CSV/formula prefixes, and pools non-SQLite sink engines with bounded wall-clock dispatch budgets.
   - **Pre-LLM Scrubbing & Grounded Schema Extraction:** Deterministic PII/secret redaction runs prior to any LLM call, untrusted inputs and custom schemas are isolated inside `<field_notes>` / `<schema_definition>` tags, and both verbatim `evidence_spans` and active JSON Schema `vertical_attributes` are verified at runtime before auto-approval.
4. **Observability, Testing & Verification Discipline:**
   - Single-line structured JSON logging via `app/logging_config.py` (never bare `print()` in application services) plus an immutable `audit_logs` trail for governance mutations.
   - Definition of Done enforced via `make check` (`ruff check .` with `E,F,I,W,S` security rules + `pytest -v`), reversible Alembic lifecycle tests (`<= 32`-char revision IDs), `evals/run_evals.py` (`--write-report` opt-in to keep working trees clean), `vitest`, `npm audit`, and GitHub Actions Security Audit CI (`bandit`, `pip-audit`, Trivy) using Superpowers `verification-before-completion` and `requesting-code-review` workflows.

---

## Repository Structure & Architecture Docs

```text
.
├── .github/
│   ├── copilot-instructions.md      # Agentic coding standards (mirrored with AGENTS.md)
│   └── workflows/
│       ├── ci.yml                   # CI Quality & Eval Gates (ruff, pytest, Alembic+pgvector, evals, npm audit, Vite build)
│       └── security-audit.yml       # Per-commit Security Audit CI (ruff S, bandit, pip-audit, npm audit, Trivy v0.36.0)
├── alembic/
│   ├── env.py                       # Alembic environment (SQLite + PostgreSQL 16)
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial_schema.py
│       ├── 0002_pgvector_and_erp_outbox.py
│       ├── 0003_tenant_config_and_payload_hash.py
│       ├── 0004_security_hardening.py
│       ├── 0005_enterprise_security.py
│       ├── 0006_commercial_schemas.py
│       └── 0007_sinks_and_usage.py
├── app/
│   ├── __init__.py
│   ├── db.py                        # SQLAlchemy engine, SessionLocal, get_db & init_db
│   ├── logging_config.py            # Structured single-line JSON logger
│   ├── main.py                      # FastAPI factory, BodySizeLimit & SecurityHeaders middleware, CORS, routers
│   ├── models.py                    # Core, Tenant, RevokedToken, OperatorUser & DistributedState ORM models
│   ├── schemas.py                   # Pydantic v2 bounded boundary schemas & ORM serializers
│   ├── security.py                  # OIDC/JWKS, HS256 JWT + jti revocation, PBKDF2, X-API-Key, RLS, rate limiter
│   ├── url_guard.py                 # SSRF-safe HTTPS + DNS/private-IP validator for outbound webhooks
│   ├── api/
│   │   ├── __init__.py
│   │   ├── audit.py                 # GET /audit-logs
│   │   ├── auth.py                  # POST /auth/login, /logout, /revoke, /demo-login, /token
│   │   ├── erp_sync.py              # GET /erp-sync/outbox, POST /erp-sync/dispatch, GET /erp-sync/circuit
│   │   ├── extraction.py            # POST /events/{id}/extract, GET /review-queue, decision
│   │   ├── ingest.py                # POST /ingest, POST /ingest/batch, GET /events, GET /events/export
│   │   ├── quarantine.py            # GET /quarantine, POST /quarantine/{id}/replay, POST /quarantine/bulk-heal
│   │   ├── search.py                # GET /search (hybrid pgvector/BM25 + semantic RRF)
│   │   ├── system.py                # GET /health, GET /metrics
│   │   └── tenants.py               # /tenant/config, /schemas, /usage, /test-alert, /users, /api-keys
│   └── services/
│       ├── alerts.py                # Non-blocking Slack / Teams Block Kit HITL alert dispatcher
│       ├── distributed_state.py     # Redis RESP2 / PostgreSQL shared rate-limit & circuit-breaker store
│       ├── erp_sync.py              # Transactional ERP outbox, HMAC webhook, Postgres upsert sink & CircuitBreaker
│       ├── extractor.py             # Vertical schema-driven ExtractedWorkOrder extraction (OpenAI/Ollama/Heuristic)
│       ├── hybrid_search.py         # Tenant-isolated pgvector/tsvector + BM25/cosine RRF search
│       ├── pii_redactor.py          # Pre-LLM PII, secret, Luhn card, IP & context-name redactor
│       ├── schema_templates.py      # Built-in vertical templates (warehouse_shrinkage, field_maintenance, logistics_pod_exception)
│       └── usage.py                 # Monthly tenant billing usage & quota metering helpers
├── docs/
│   ├── COMMERCIAL_PITCH.md          # Product positioning, pricing tiers & enterprise security one-pager
│   ├── SCOPING_MEMO.md              # 1-page FDE architectural trade-off & rollout memo
│   └── RUNBOOK.md                   # PostgreSQL indexing, P95 latency triage & rollback runbook
├── evals/
│   ├── golden_dataset.jsonl         # 50 curated tricky field-ops test cases
│   ├── latest_eval_report.json      # Machine-readable CI evaluation report
│   ├── latest_eval_report.md        # Markdown summary of CI quality gates
│   └── run_evals.py                 # Evaluation runner enforcing pass/fail CI gates
├── frontend/
│   ├── Dockerfile                   # Multi-stage Node 22 build + non-root Nginx (:8080)
│   ├── nginx.conf                   # Hardened Nginx CSP/security headers + /api/ reverse proxy
│   ├── index.html
│   ├── package.json                 # React 19 + TypeScript 5.7 + Vite 8 + Vitest 5
│   └── src/
│       ├── App.tsx                  # 5-tab Ops Control Plane (sessionStorage + /auth/logout revocation)
│       ├── App.css
│       ├── App.test.tsx             # Vitest + React Testing Library E2E suite
│       ├── LoginGate.tsx            # Operator Password Login & Demo Workspace Login Gate
│       ├── api.ts                   # Typed FastAPI client with Bearer JWT & FormData batch upload
│       ├── formatters.ts            # Human-readable status, INR & timestamp formatters
│       ├── main.tsx
│       └── vite-env.d.ts
├── scripts/
│   ├── generate_enterprise_data.py  # 10k stratified dirty dataset generator + benchmark runner
│   └── seed_live_demo.py            # Interactive demo database seeder
├── tests/
│   ├── test_auth_and_erp.py         # JWT auth, PII boundary, pgvector dialect, ERP outbox & circuit breaker tests
│   ├── test_auth_and_tenant_config.py # 409 hash conflict, demo-login gate, X-API-Key, tenant rules & Ollama tests
│   ├── test_bulk_heal_and_batch.py  # Rule-based bulk quarantine auto-healing & JSON/CSV/JSONL batch ingest tests
│   ├── test_commercial_schemas.py   # Vertical templates & schema-driven extraction tests
│   ├── test_evals.py                # Golden-dataset CI gate verification
│   ├── test_extraction.py           # PII scrubbing, grounding & > ₹50k routing tests
│   ├── test_hybrid_search.py        # RRF ranking, tenant isolation & RBAC audit log tests
│   ├── test_ingest.py               # Persistence, idempotency, quarantine, replay & /metrics tests
│   ├── test_migrations.py           # Alembic upgrade/downgrade + VARCHAR(32) revision ID test
│   ├── test_security_hardening.py   # Production fail-closed auth, OIDC, RLS/jti, SSRF, distributed state & DoS tests
│   └── test_sinks_and_usage.py      # HMAC-SHA256 webhooks, Postgres upsert sink, Slack HITL & usage metering tests
├── .dockerignore
├── .env.example                     # Sample environment variables (SQLite dev + Prod JWT/OIDC/TLS)
├── AGENTS.md                        # Repository engineering standards & Definition of Done
├── Caddyfile                        # Production TLS reverse proxy (:80 / :443 -> frontend:8080)
├── Dockerfile                       # Non-root FastAPI production container image + HEALTHCHECK
├── Makefile                         # run, lint, test, security, migrate, seed, demo-seed, eval, ui-test, check
├── alembic.ini                      # Alembic migration configuration
├── docker-compose.yml               # Local full-stack Compose (loopback pgvector + FastAPI + non-root Nginx)
├── docker-compose.prod.yml          # Production Compose (pgvector RLS + migrate + API + Nginx + Caddy TLS + Ollama)
├── pyproject.toml                   # Ruff (E,F,I,W,S) & pytest configuration
├── requirements.txt                 # Pinned Python dev + runtime dependencies
├── requirements-prod.txt            # Minimal runtime-only dependencies for production Docker image
└── README.md
```

- **Commercial Pitch, Pricing & Security One-Pager:** [docs/COMMERCIAL_PITCH.md](docs/COMMERCIAL_PITCH.md)
- **Architecture & Trade-Off Memo:** [docs/SCOPING_MEMO.md](docs/SCOPING_MEMO.md)
- **Production Operations Runbook:** [docs/RUNBOOK.md](docs/RUNBOOK.md)
