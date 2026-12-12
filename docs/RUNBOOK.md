# Production Operations Runbook — `field-ops-sync-copilot`

## 1. Service Health & Telemetry Checks

```bash
# Liveness check
curl -s http://127.0.0.1:8000/health

# Per-tenant ingestion, quarantine, and HITL backlog counts
curl -s -H "X-Tenant-ID: default_tenant" http://127.0.0.1:8000/metrics
```

## 2. Database Indexing & Query Strategy (PostgreSQL 16)

All hot query paths are backed by targeted indexes defined in [app/models.py](file:///Users/Avinash/FDE/app/models.py):
- `processed_events`:
  - `UNIQUE INDEX` on `idempotency_key` — O(1) B-tree lookup for deduplication and race-safe `IntegrityError` protection.
  - `INDEX` on `tenant_id` and `site_code` — prevents full table scans on `GET /events`, `GET /search`, and tenant isolation filters.
- `quarantined_events`:
  - `INDEX` on `tenant_id` and `status` — keeps `GET /quarantine?status=quarantined` fast as historical replayed rows grow.
- `extracted_insights`:
  - `UNIQUE INDEX` on `event_id`, `INDEX` on `tenant_id` and `review_status` — accelerates HITL queue polling.
- `audit_logs`:
  - `INDEX` on `tenant_id` and `action` — fast compliance queries for `quarantine_replay`, `review_decision`, and `data_export`.

### Recommended Production Composite Indexes (High Scale)
When `processed_events` exceeds 5M rows per tenant, add composite indexes in Postgres:
```sql
CREATE INDEX CONCURRENTLY idx_processed_tenant_site_ingested
  ON processed_events (tenant_id, site_code, ingested_at DESC);

CREATE INDEX CONCURRENTLY idx_insights_tenant_review_created
  ON extracted_insights (tenant_id, review_status, created_at DESC);
```

## 3. Troubleshooting High P95 Latency

1. **Ingestion `/ingest` latency spike:**
   - Check Postgres connection pool saturation / `pg_stat_activity` for lock waits on `processed_events`.
   - Verify `pool_pre_ping=True` in [app/db.py](file:///Users/Avinash/FDE/app/db.py) is not masking network packet loss between API and DB.
2. **Extraction `/events/{id}/extract` P95 > 2s:**
   - If `LLM_API_KEY` is configured, inspect upstream LLM API response times; timeout is capped at `20.0s` in [app/services/extractor.py](file:///Users/Avinash/FDE/app/services/extractor.py) with deterministic offline fallback.
   - Verify offline fallback performance via `make eval` (target P95 `< 5 ms`).
3. **Quarantine backlog surge (`quarantined_open_total` spiking):**
   - Inspect `GET /quarantine?status=quarantined` and group by `error_reason` + `source_hint` to identify which legacy ERP connector firmware drifted.
   - Patch & replay individual records via `POST /quarantine/{id}/replay` (`ops_manager` or `admin` role required).

## 4. Rollback & Recovery Procedures

- **Bad extractor/prompt change:** Revert commit (`git revert <sha>`), re-run `make eval && make check` to confirm all 5 quality gates pass (`PII >= 98%`, `Category/Urgency/SKU F1 >= 90%`, `Grounding >= 95%`), and redeploy.
- **Accidental quarantine replay:** Every replay writes an immutable row in `audit_logs` (`action="quarantine_replay"`) and preserves `raw_payload` in `quarantined_events` (`status="replayed"`, `replayed_at`). Use `GET /audit-logs?action=quarantine_replay` to identify affected `idempotency_key`s.
- **Database backup/restore (Docker Postgres):**
  ```bash
  docker exec field_ops_postgres pg_dump -U fde_user field_ops > backup_$(date +%F).sql
  ```
