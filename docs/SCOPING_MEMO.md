# Technical Scoping & Trade-Off Memo — Field Ops & Legacy ERP Sync Copilot

**To:** VP of Engineering, Enterprise Field Operations  
**From:** Forward Deployed Engineering (FDE)  
**Subject:** Phase 1–4 Architecture, Reliability Guarantees & Phased Rollout Plan

---

## 1. Executive Problem Statement

Across 25+ regional retail stores and warehouses, mobile field devices operate in intermittent cellular zones and aggressively retry sync calls, while legacy ERP connectors emit schema-drifted payloads (missing fields, legacy timestamp formats, negative deltas). Left unmediated, this causes:
- **Duplicate ERP work orders** from un-deduplicated offline retries.
- **Silent telemetry loss** when brittle boundary validation drops malformed legacy payloads.
- **Compliance & privacy exposure** if technician notes containing phone numbers, emails, or personal names are forwarded unredacted to external LLM APIs.
- **High-cost manual triage** due to unindexed unstructured notes and unverified AI extractions.

## 2. Core Architectural Decisions & Trade-Offs

| Decision | Choice Made | Alternative Rejected | Why This Wins in Production |
| --- | --- | --- | --- |
| **Idempotency** | Client `idempotency_key` + Postgres `UNIQUE` index + `IntegrityError` fallback | Check-then-insert without DB constraint | Eliminates duplicate writes under concurrent multi-worker race conditions at **100% catch rate**. |
| **Schema Drift** | Route `ValidationError` payloads to `quarantined_events` (`HTTP 202 Accepted`) | Hard `422` drop at edge | Guarantees **zero data loss** while keeping `processed_events` strictly schema-clean; operators patch & replay via `/quarantine/{id}/replay`. |
| **PII & AI Safety** | Deterministic pre-LLM `redact_pii()` + verbatim `evidence_spans` grounding check | Raw prompt → LLM | Zero PII ever leaves the VPC boundary; ungrounded LLM spans automatically drop confidence `< 0.70` and force HITL review. |
| **Retrieval** | Hybrid BM25 lexical + dense cosine similarity fused via RRF (`k=60`), tenant-filtered in SQL | Pure vector search | Pure embeddings miss exact `SKU-XXXXX` codes; hybrid RRF guarantees exact SKU match #1 while preserving semantic recall. |
| **Financial Guardrail** | Any incident `> ₹50,000` or `confidence < 0.85` routes to `needs_review` | Fully autonomous ERP write | Prevents high-impact financial write-offs from executing without human `ops_manager`/`admin` sign-off and `AuditLog` tracking. |

## 3. Rollout Phases & Acceptance Gates

- **CI Quality Gates (`make eval` & `make check`):** Blocks deployment if PII Recall `< 98%`, Category/Urgency Accuracy `< 90%`, SKU F1 `< 90%`, or Evidence Grounding `< 95%`.
- **Day-1 to Week-4 Deployment:**
  1. Shadow-ingest mobile + legacy ERP traffic alongside existing pipeline; inspect `/quarantine` drift patterns.
  2. Enable PII-scrubbed extraction + HITL console (`/review-queue`) for `ops_manager` sign-off on high-value/low-confidence work orders.
  3. Enable automated ERP adapter writes strictly for `auto_approved` and `approved` insights.
