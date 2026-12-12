export type OperatorRole = "field_tech" | "ops_manager" | "admin";

export interface OperatorHeaders {
  tenantId: string;
  role: OperatorRole;
  bearerToken?: string;
}

export interface TenantMetrics {
  tenant_id: string;
  processed_events_total: number;
  quarantined_open_total: number;
  quarantined_replayed_total: number;
  insights_total: number;
  insights_needs_review_total: number;
  insights_auto_approved_total: number;
  insights_approved_total: number;
  insights_rejected_total: number;
  total_pii_redacted: number;
  erp_pending_total: number;
  erp_synced_total: number;
}

export interface ProcessedEventRecord {
  id: number;
  tenant_id: string;
  idempotency_key: string;
  device_id: string;
  site_code: string;
  raw_notes: string;
  payload: Record<string, unknown>;
  ingested_at: string;
}

export interface HybridSearchHit {
  event_id: number;
  tenant_id: string;
  idempotency_key: string;
  site_code: string;
  device_id: string;
  lexical_score: number;
  semantic_score: number;
  rrf_score: number;
  redacted_snippet: string;
}

export interface QuarantinedEventRecord {
  id: number;
  tenant_id: string;
  raw_payload: unknown;
  error_reason: string;
  source_hint: string | null;
  status: "quarantined" | "replayed";
  created_at: string;
  replayed_at: string | null;
}

export interface ExtractedWorkOrder {
  incident_category: string;
  urgency: string;
  sku_codes: string[];
  estimated_financial_impact_inr: number | null;
  recommended_action: string;
  evidence_spans: string[];
  confidence_score: number;
  requires_human_review: boolean;
}

export interface ExtractedInsightRecord {
  id: number;
  event_id: number;
  tenant_id: string;
  redacted_notes: string;
  pii_redacted_count: number;
  structured_data: ExtractedWorkOrder;
  confidence_score: number;
  review_status: "auto_approved" | "needs_review" | "approved" | "rejected";
  created_at: string;
  reviewed_at: string | null;
}

export interface ErpSyncJobRecord {
  id: number;
  tenant_id: string;
  insight_id: number;
  event_id: number;
  target_system: string;
  idempotency_key: string;
  erp_payload: Record<string, unknown>;
  status: string;
  attempt_count: number;
  max_attempts: number;
  last_error: string | null;
  external_erp_ref: string | null;
  created_at: string;
  synced_at: string | null;
}

export interface ErpDispatchSummary {
  processed: number;
  synced: number;
  retried: number;
  failed: number;
  skipped_circuit_open: number;
  circuit_state: string;
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

async function apiFetch<T>(
  path: string,
  headersCtx: OperatorHeaders,
  init?: RequestInit,
  signal?: AbortSignal
): Promise<T> {
  const authHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Tenant-ID": headersCtx.tenantId,
    "X-Operator-Role": headersCtx.role,
  };
  if (headersCtx.bearerToken?.trim()) {
    authHeaders.Authorization = `Bearer ${headersCtx.bearerToken.trim()}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    signal,
    headers: {
      ...authHeaders,
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return (await res.json()) as T;
}

export function fetchMetrics(ctx: OperatorHeaders, signal?: AbortSignal): Promise<TenantMetrics> {
  return apiFetch<TenantMetrics>("/metrics", ctx, undefined, signal);
}

export function fetchEvents(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<{ items: ProcessedEventRecord[]; total: number }> {
  return apiFetch("/events?limit=25", ctx, undefined, signal);
}

export function extractEvent(
  ctx: OperatorHeaders,
  eventId: number,
  force: boolean = false
): Promise<ExtractedInsightRecord> {
  const qs = force ? "?force=true" : "";
  return apiFetch(`/events/${eventId}/extract${qs}`, ctx, { method: "POST" });
}

export function runHybridSearch(
  ctx: OperatorHeaders,
  query: string,
  signal?: AbortSignal
): Promise<{ hits: HybridSearchHit[]; total: number }> {
  return apiFetch(`/search?q=${encodeURIComponent(query)}&limit=10`, ctx, undefined, signal);
}

export function fetchQuarantine(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<{ items: QuarantinedEventRecord[]; total: number }> {
  return apiFetch("/quarantine?status=quarantined&limit=25", ctx, undefined, signal);
}

export function replayQuarantine(
  ctx: OperatorHeaders,
  quarantineId: number,
  patchedPayload: unknown
): Promise<unknown> {
  return apiFetch(`/quarantine/${quarantineId}/replay`, ctx, {
    method: "POST",
    body: JSON.stringify(patchedPayload),
  });
}

export function fetchReviewQueue(
  ctx: OperatorHeaders,
  status: string = "needs_review",
  signal?: AbortSignal
): Promise<{ items: ExtractedInsightRecord[]; total: number }> {
  return apiFetch(
    `/review-queue?status=${encodeURIComponent(status)}&limit=50`,
    ctx,
    undefined,
    signal
  );
}

export function submitReviewDecision(
  ctx: OperatorHeaders,
  insightId: number,
  decision: "approved" | "rejected",
  reviewerNote: string
): Promise<ExtractedInsightRecord> {
  return apiFetch(`/review-queue/${insightId}/decision`, ctx, {
    method: "POST",
    body: JSON.stringify({ decision, reviewer_note: reviewerNote }),
  });
}

export function fetchErpOutbox(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<{ items: ErpSyncJobRecord[]; total: number }> {
  return apiFetch("/erp-sync/outbox?limit=25", ctx, undefined, signal);
}

export function dispatchErpOutbox(ctx: OperatorHeaders): Promise<ErpDispatchSummary> {
  return apiFetch("/erp-sync/dispatch", ctx, { method: "POST" });
}

export function mintDevToken(ctx: OperatorHeaders): Promise<{ access_token: string }> {
  return apiFetch("/auth/token", ctx, {
    method: "POST",
    body: JSON.stringify({ tenant_id: ctx.tenantId, role: ctx.role }),
  });
}

export function ingestRawEvent(
  ctx: OperatorHeaders,
  rawPayload: Record<string, unknown>
): Promise<{ status: string; idempotency_key?: string; quarantine_id?: number; error_reason?: string }> {
  return apiFetch("/ingest", ctx, {
    method: "POST",
    body: JSON.stringify(rawPayload),
  });
}
