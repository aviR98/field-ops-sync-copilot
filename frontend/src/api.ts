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
  schema_template_key?: string;
  vertical_attributes?: Record<string, unknown>;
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

export interface DemoSession {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: {
    email: string;
    tenant_id: string;
    role: OperatorRole;
  };
}

export interface TenantConfigRecord {
  tenant_id: string;
  display_name: string;
  auto_approve_confidence: number;
  financial_escalation_threshold_inr: number;
  llm_provider: "heuristic" | "ollama" | "openai";
  erp_webhook_url: string | null;
  sink_type: "webhook" | "postgres_upsert" | "mock";
  webhook_signing_secret: string;
  revealed_webhook_signing_secret?: string | null;
  target_postgres_dsn: string | null;
  has_target_postgres_dsn: boolean;
  target_table_name: string;
  slack_alert_webhook_url: string | null;
  monthly_event_quota: number;
  updated_at: string;
}

export interface TenantConfigUpdate {
  display_name?: string | null;
  auto_approve_confidence: number;
  financial_escalation_threshold_inr: number;
  llm_provider: "heuristic" | "ollama" | "openai";
  erp_webhook_url?: string | null;
  sink_type?: "webhook" | "postgres_upsert" | "mock";
  target_postgres_dsn?: string | null;
  target_table_name?: string;
  slack_alert_webhook_url?: string | null;
  monthly_event_quota?: number;
}

export interface TenantSchemaTemplateInfo {
  template_key: string;
  name: string;
  description: string;
  json_schema: Record<string, unknown>;
}

export interface TenantSchemaDefinitionRecord {
  id: number | null;
  tenant_id: string;
  template_key: string;
  name: string;
  description: string;
  json_schema: Record<string, unknown>;
  is_active: boolean;
  updated_at: string;
}

export interface TenantSchemasResponse {
  active_schema: TenantSchemaDefinitionRecord;
  available_templates: TenantSchemaTemplateInfo[];
}

export interface TenantUsageResponse {
  tenant_id: string;
  billing_month: string;
  events_ingested: number;
  events_quarantined: number;
  ai_extractions: number;
  erp_dispatches: number;
  monthly_event_quota: number;
  utilization_pct: number;
  updated_at: string;
}

export interface TenantApiKeyRecord {
  id: number;
  tenant_id: string;
  key_prefix: string;
  label: string;
  role: OperatorRole;
  is_active: boolean;
  created_at: string;
}

export interface TenantApiKeyCreatedResponse {
  api_key: string;
  record: TenantApiKeyRecord;
}

export interface BulkHealRequest {
  field_renames: Record<string, string>;
  default_values: Record<string, unknown>;
  limit?: number;
}

export interface BulkHealResponse {
  matched: number;
  replayed: number;
  still_quarantined: number;
}

export interface BatchIngestSummary {
  total: number;
  ingested: number;
  duplicate_ignored: number;
  conflicts: number;
  quarantined: number;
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
    "X-Tenant-ID": headersCtx.tenantId,
    "X-Operator-Role": headersCtx.role,
  };
  if (!(init?.body instanceof FormData)) {
    authHeaders["Content-Type"] = "application/json";
  }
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

export async function demoLogin(
  email: string,
  tenantId: string,
  role: OperatorRole,
  demoPasscode?: string
): Promise<DemoSession> {
  const res = await fetch(`${API_BASE}/auth/demo-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email,
      tenant_id: tenantId,
      role,
      demo_passcode: demoPasscode?.trim() || null,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return (await res.json()) as DemoSession;
}

export async function passwordLogin(
  email: string,
  password: string,
  tenantId: string
): Promise<DemoSession> {
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, tenant_id: tenantId }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return (await res.json()) as DemoSession;
}

export async function logoutSession(ctx: OperatorHeaders): Promise<void> {
  if (!ctx.bearerToken?.trim()) return;
  try {
    await apiFetch<{ status: string }>("/auth/logout", ctx, { method: "POST" });
  } catch {
    // Ignore transport failures during local sign-out cleanup.
  }
}

export function ingestBatchFile(ctx: OperatorHeaders, file: File): Promise<BatchIngestSummary> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch("/ingest/batch", ctx, {
    method: "POST",
    body: form,
  });
}

export function bulkHealQuarantine(
  ctx: OperatorHeaders,
  payload: BulkHealRequest
): Promise<BulkHealResponse> {
  return apiFetch("/quarantine/bulk-heal", ctx, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchTenantConfig(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<TenantConfigRecord> {
  return apiFetch("/tenant/config", ctx, undefined, signal);
}

export function updateTenantConfig(
  ctx: OperatorHeaders,
  payload: TenantConfigUpdate
): Promise<TenantConfigRecord> {
  return apiFetch("/tenant/config", ctx, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function fetchTenantApiKeys(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<TenantApiKeyRecord[]> {
  return apiFetch("/tenant/api-keys", ctx, undefined, signal);
}

export function createTenantApiKey(
  ctx: OperatorHeaders,
  label: string,
  role: OperatorRole
): Promise<TenantApiKeyCreatedResponse> {
  return apiFetch("/tenant/api-keys", ctx, {
    method: "POST",
    body: JSON.stringify({ label, role }),
  });
}

export function revokeTenantApiKey(
  ctx: OperatorHeaders,
  keyId: number
): Promise<TenantApiKeyRecord> {
  return apiFetch(`/tenant/api-keys/${keyId}`, ctx, {
    method: "DELETE",
  });
}

export function fetchTenantSchemas(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<TenantSchemasResponse> {
  return apiFetch("/tenant/schemas", ctx, undefined, signal);
}

export function updateTenantSchema(
  ctx: OperatorHeaders,
  payload: { template_key: string; name?: string; description?: string }
): Promise<TenantSchemasResponse> {
  return apiFetch("/tenant/schemas", ctx, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function fetchTenantUsage(
  ctx: OperatorHeaders,
  signal?: AbortSignal
): Promise<TenantUsageResponse> {
  return apiFetch("/tenant/usage", ctx, undefined, signal);
}

export function rotateWebhookSigningSecret(
  ctx: OperatorHeaders
): Promise<TenantConfigRecord> {
  return apiFetch("/tenant/config/rotate-signing-secret", ctx, {
    method: "POST",
  });
}

export function sendTestHitlAlert(
  ctx: OperatorHeaders
): Promise<{ delivered: boolean; detail: string }> {
  return apiFetch("/tenant/test-alert", ctx, {
    method: "POST",
  });
}
