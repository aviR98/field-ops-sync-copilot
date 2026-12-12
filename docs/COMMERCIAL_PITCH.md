# Field Ops & Legacy ERP Sync Copilot — Commercial Pitch & Security One-Pager

> **Zero-loss edge ingestion, PII-safe AI extraction, human sign-off on high-value exceptions, and verified delivery into legacy ERPs or Postgres.**

---

## 1. Product Positioning: Why Teams Switch from Raw Zapier / n8n Scripts

Horizontal automation tools (`Zapier`, `n8n`, `Make`, raw Python cron jobs) move clean JSON from Point A to Point B—and silently break when **field reality** collides with **finance & ERP rules**:

| Operational Challenge | Raw Automation (`Zapier` / `n8n` / Scripts) | Field Ops & Legacy ERP Sync Copilot |
| --- | --- | --- |
| **Offline Mobile Retries & Mutated Payloads** | Duplicate work orders created on flaky 4G reconnects | Database `UNIQUE` idempotency + SHA-256 `payload_hash` returning `200 duplicate_ignored` or `409 Conflict` |
| **Firmware & Legacy CSV Schema Drift** | Rows silently fail (`422`) or stall the whole batch | Zero-drop Dead-Letter Quarantine (`HTTP 202`) + UI rule-based **Bulk Auto-Heal** & JSON Patch Replay |
| **Technician PII in Prompts** | Phone numbers, emails & names sent straight to external LLMs | Deterministic pre-LLM PII redaction (`[REDACTED_PHONE]`, `[REDACTED_EMAIL]`, `[REDACTED_PERSON]`) verified at `100%` eval recall |
| **LLM Hallucinations on Financial Impact** | Unverified numbers pushed straight into ERP | Verbatim `evidence_spans` verifier + confidence/INR router + Slack Block Kit HITL escalations |
| **Brittle Legacy ERP Outages** | Retry storms or dropped records | Transactional `erp_sync_outbox` + per-tenant `CircuitBreaker` + `HMAC-SHA256` webhooks & idempotent `Postgres Upsert` |
| **Zero Regression Visibility** | Silent prompt/regex breakage after deploys | 50-case golden evaluation gate (`make eval`) + monthly tenant usage metering |

---

## 2. Transparent Pricing Tiers

| Tier | Target Buyer | Monthly Price | Included Quotas & Capabilities |
| --- | --- | --- | --- |
| **Community Self-Hosted** | Solo builders, consulting FDEs & dev teams | **$0 (Free)** | Open-source Docker Compose stack (`pgvector`, FastAPI, React Ops Console), all **3 Vertical Templates** (`warehouse_shrinkage`, `field_maintenance`, `logistics_pod_exception`), BYOM Ollama/OpenAI, 50-case Golden Eval harness |
| **Team Pro (Managed Cloud / Pilot)** | Multi-site retail, warehouse, field service & 3PL teams | **$49 / month** *(10,000 events included)* | Hosted multi-tenant control plane (`10,000` ingested events/mo, `$5` per additional `5,000`), **HMAC-SHA256 signed webhooks**, **Postgres Upsert sink**, Slack/Teams HITL alerts, scoped `fops_live_*` API keys, and 90-day immutable audit retention |
| **Enterprise VPC** | Regulated logistics, cold-chain pharma & large ERP fleets | **Custom (Annual)** | Dedicated single-tenant deployment inside customer AWS/GCP/Azure VPC (`Caddyfile` TLS + PostgreSQL RLS), custom vertical JSON Schemas + pinned customer golden evals, OIDC/SSO JWKS integration, and SLA support |

---

## 3. Enterprise Security & Compliance One-Pager

1. **Zero-PII LLM Egress:** Every free-text technician note passes through [app/services/pii_redactor.py](app/services/pii_redactor.py) *before* touching OpenAI, Ollama, `audit_logs`, or Slack HITL Block Kit alerts (`100.00%` PII Recall in golden evals). Supports **DPDP Act (India)** and **GDPR** data minimization principles by design.
2. **Fail-Closed Identity & Tenant Isolation:**
   * HS256 JWT (`POST /auth/login` / `POST /auth/demo-login`) with server-side `jti` token revocation (`POST /auth/logout`), OIDC JWKS verification, and SHA-256 hashed machine `X-API-Key` credentials.
   * Row-level tenant pre-filtering at application query boundaries plus native **PostgreSQL Row-Level Security (`tenant_isolation` RLS policies)** across tenant tables.
3. **SSRF & Payload Hardening:**
   * Outbound ERP webhooks, Slack webhooks, and target Postgres DSNs validate hostnames, resolve DNS prior to connection, block `localhost`/`169.254.169.254`/RFC1918 private IPs, disable redirects, and sign every webhook body with per-tenant `HMAC-SHA256` (`X-FieldOps-Signature: sha256=...`).
   * Strict JSON depth/node/size bounds and allowlisted SQL identifiers protect ingestion and `postgres_upsert` sinks against DoS and injection.
4. **Immutable Auditability:** Every HITL review decision, quarantine replay/bulk heal, schema switch, secret rotation, API key issuance, and ERP dispatch appends to `audit_logs`.
