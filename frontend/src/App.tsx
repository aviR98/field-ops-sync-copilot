import {
  ChangeEvent,
  FormEvent,
  ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import LoginGate from "./LoginGate.tsx";
import {
  DemoSession,
  ErpSyncJobRecord,
  ExtractedInsightRecord,
  HybridSearchHit,
  OperatorHeaders,
  OperatorRole,
  ProcessedEventRecord,
  QuarantinedEventRecord,
  TenantApiKeyRecord,
  TenantMetrics,
  TenantSchemaDefinitionRecord,
  TenantSchemaTemplateInfo,
  TenantUsageResponse,
  bulkHealQuarantine,
  createTenantApiKey,
  dispatchErpOutbox,
  extractEvent,
  fetchErpOutbox,
  fetchEvents,
  fetchMetrics,
  fetchQuarantine,
  fetchReviewQueue,
  fetchTenantApiKeys,
  fetchTenantConfig,
  fetchTenantSchemas,
  fetchTenantUsage,
  ingestBatchFile,
  ingestRawEvent,
  logoutSession,
  replayQuarantine,
  revokeTenantApiKey,
  rotateWebhookSigningSecret,
  runHybridSearch,
  sendTestHitlAlert,
  submitReviewDecision,
  updateTenantConfig,
  updateTenantSchema,
} from "./api.ts";
import { formatInr, formatStatusLabel, formatTimestamp } from "./formatters.ts";

type ActiveTab = "telemetry" | "quarantine" | "review" | "erp" | "settings";

const VALID_TABS: readonly ActiveTab[] = ["telemetry", "quarantine", "review", "erp", "settings"];
const SESSION_STORAGE_KEY = "field_ops_demo_session";

function loadStoredSession(): DemoSession | null {
  if (typeof window === "undefined") return null;
  try {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as DemoSession;
    if (parsed?.access_token && parsed?.user?.tenant_id && parsed?.user?.role) {
      return parsed;
    }
  } catch {
    return null;
  }
  return null;
}

function readInitialTab(): ActiveTab {
  if (typeof window === "undefined") return "telemetry";
  const tab = new URLSearchParams(window.location.search).get("tab");
  return VALID_TABS.includes(tab as ActiveTab) ? (tab as ActiveTab) : "telemetry";
}

function renderHighlightedEvidence(text: string, spans: string[]): ReactNode {
  const validSpans = spans.filter((s) => s.length > 0 && text.includes(s));
  if (validSpans.length === 0) return text;
  const primary = validSpans[0];
  const idx = text.indexOf(primary);
  if (idx === -1) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="evidence-highlight">{primary}</mark>
      {text.slice(idx + primary.length)}
    </>
  );
}

function statusBadgeClass(status: string): string {
  if (status === "auto_approved" || status === "approved" || status === "synced") return "ok";
  if (
    status === "needs_review" ||
    status === "quarantined" ||
    status === "pending" ||
    status === "retry_scheduled"
  ) {
    return "warn";
  }
  if (status === "rejected" || status === "failed" || status === "critical") return "crit";
  return "info";
}

function NavIcon({ name }: { name: ActiveTab }) {
  if (name === "telemetry") {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        aria-hidden="true"
      >
        <path d="M3 3v18h18" />
        <path d="m19 9-5 5-4-4-3 3" />
      </svg>
    );
  }
  if (name === "quarantine") {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        aria-hidden="true"
      >
        <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
        <path d="M12 9v4" />
        <path d="M12 17h.01" />
      </svg>
    );
  }
  if (name === "review") {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        aria-hidden="true"
      >
        <path d="M9 11l3 3L22 4" />
        <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
      </svg>
    );
  }
  if (name === "settings") {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="3" />
        <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
      </svg>
    );
  }
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden="true"
    >
      <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
      <path d="m3.3 7 8.7 5 8.7-5" />
      <path d="M12 22V12" />
    </svg>
  );
}

export default function App() {
  const [session, setSession] = useState<DemoSession | null>(loadStoredSession);
  const [activeTab, setActiveTab] = useState<ActiveTab>(readInitialTab);
  const [isSyncing, setIsSyncing] = useState(false);

  const tenantId = session?.user.tenant_id ?? "default_tenant";
  const role: OperatorRole = session?.user.role ?? "ops_manager";
  const bearerToken = session?.access_token ?? "";
  const operatorEmail = session?.user.email ?? "";

  const [metrics, setMetrics] = useState<TenantMetrics | null>(null);
  const [events, setEvents] = useState<ProcessedEventRecord[]>([]);
  const [allInsights, setAllInsights] = useState<ExtractedInsightRecord[]>([]);
  const [selectedInsight, setSelectedInsight] = useState<ExtractedInsightRecord | null>(null);
  const [extractingEventId, setExtractingEventId] = useState<number | null>(null);

  const [siteFilter, setSiteFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<HybridSearchHit[] | null>(null);

  const [quarantineItems, setQuarantineItems] = useState<QuarantinedEventRecord[]>([]);
  const [patchDrafts, setPatchDrafts] = useState<Record<number, string>>({});
  const [healOldKey, setHealOldKey] = useState("warehouse_id");
  const [healNewKey, setHealNewKey] = useState("site_code");
  const [healDefaultKey, setHealDefaultKey] = useState("site_code");
  const [healDefaultVal, setHealDefaultVal] = useState("BLR-WH-01");

  const [reviewItems, setReviewItems] = useState<ExtractedInsightRecord[]>([]);
  const [erpJobs, setErpJobs] = useState<ErpSyncJobRecord[]>([]);

  const [cfgDisplayName, setCfgDisplayName] = useState("");
  const [cfgConfidence, setCfgConfidence] = useState("0.85");
  const [cfgThresholdInr, setCfgThresholdInr] = useState("50000");
  const [cfgProvider, setCfgProvider] = useState<"heuristic" | "ollama" | "openai">("heuristic");
  const [cfgWebhookUrl, setCfgWebhookUrl] = useState("");
  const [cfgSinkType, setCfgSinkType] = useState<"webhook" | "postgres_upsert" | "mock">("webhook");
  const [cfgSigningSecret, setCfgSigningSecret] = useState("");
  const [cfgTargetDsn, setCfgTargetDsn] = useState("");
  const [cfgTargetTable, setCfgTargetTable] = useState("synced_work_orders");
  const [cfgSlackUrl, setCfgSlackUrl] = useState("");
  const [cfgMonthlyQuota, setCfgMonthlyQuota] = useState("10000");
  const [activeSchema, setActiveSchema] = useState<TenantSchemaDefinitionRecord | null>(null);
  const [availableTemplates, setAvailableTemplates] = useState<TenantSchemaTemplateInfo[]>([]);
  const [tenantUsage, setTenantUsage] = useState<TenantUsageResponse | null>(null);
  const [quickstartDismissed, setQuickstartDismissed] = useState(false);
  const [apiKeys, setApiKeys] = useState<TenantApiKeyRecord[]>([]);
  const [newKeyLabel, setNewKeyLabel] = useState("");
  const [newKeyRole, setNewKeyRole] = useState<OperatorRole>("field_tech");
  const [revealedRawKey, setRevealedRawKey] = useState<string | null>(null);

  const [banner, setBanner] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const [showIngestModal, setShowIngestModal] = useState(false);
  const [ingestDraft, setIngestDraft] = useState("");

  const activeAbortRef = useRef<AbortController | null>(null);

  const insightByEventId = useMemo(() => {
    const map = new Map<number, ExtractedInsightRecord>();
    for (const item of allInsights) {
      map.set(item.event_id, item);
    }
    return map;
  }, [allInsights]);

  const uniqueSites = useMemo(() => {
    return Array.from(new Set(events.map((e) => e.site_code))).sort();
  }, [events]);

  const filteredEvents = useMemo(() => {
    return events.filter((ev) => {
      if (siteFilter !== "all" && ev.site_code !== siteFilter) return false;
      const ins = insightByEventId.get(ev.id);
      const st = ins?.review_status ?? "not_extracted";
      if (statusFilter !== "all" && st !== statusFilter) return false;
      return true;
    });
  }, [events, siteFilter, statusFilter, insightByEventId]);

  const switchTab = (tab: ActiveTab) => {
    setActiveTab(tab);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", tab);
      window.history.replaceState({}, "", url.toString());
    }
  };

  // Fetch only /metrics + data needed for the currently visible tab (with AbortController).
  const refreshActiveView = useCallback(
    async (targetTab: ActiveTab = activeTab) => {
      if (!session) return;
      activeAbortRef.current?.abort();
      const controller = new AbortController();
      activeAbortRef.current = controller;
      const { signal } = controller;
      const ctx: OperatorHeaders = { tenantId, role, bearerToken };

      setIsSyncing(true);
      try {
        setBanner((prev) => (prev?.kind === "error" ? null : prev));

        if (targetTab === "telemetry") {
          const [m, ev, allIns] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchEvents(ctx, signal),
            fetchReviewQueue(ctx, "all", signal),
          ]);
          setMetrics(m);
          setEvents(ev.items);
          setAllInsights(allIns.items);
          setReviewItems(allIns.items.filter((item) => item.review_status === "needs_review"));
        } else if (targetTab === "quarantine") {
          const [m, q] = await Promise.all([fetchMetrics(ctx, signal), fetchQuarantine(ctx, signal)]);
          setMetrics(m);
          setQuarantineItems(q.items);
          setPatchDrafts((prev) => {
            const next = { ...prev };
            for (const item of q.items) {
              if (!(item.id in next)) {
                next[item.id] = JSON.stringify(item.raw_payload, null, 2);
              }
            }
            return next;
          });
        } else if (targetTab === "review") {
          const [m, rq] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchReviewQueue(ctx, "needs_review", signal),
          ]);
          setMetrics(m);
          setReviewItems(rq.items);
        } else if (targetTab === "erp") {
          const [m, erp] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchErpOutbox(ctx, signal),
          ]);
          setMetrics(m);
          setErpJobs(erp.items);
        } else {
          const [m, u, sc] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchTenantUsage(ctx, signal),
            fetchTenantSchemas(ctx, signal),
          ]);
          setMetrics(m);
          setTenantUsage(u);
          setActiveSchema(sc.active_schema);
          setAvailableTemplates(sc.available_templates);
          if (role === "ops_manager" || role === "admin") {
            const cfg = await fetchTenantConfig(ctx, signal);
            setCfgDisplayName(cfg.display_name);
            setCfgConfidence(String(cfg.auto_approve_confidence));
            setCfgThresholdInr(String(cfg.financial_escalation_threshold_inr));
            setCfgProvider(cfg.llm_provider);
            setCfgWebhookUrl(cfg.erp_webhook_url ?? "");
            setCfgSinkType(cfg.sink_type ?? "webhook");
            setCfgSigningSecret(cfg.webhook_signing_secret ?? "");
            setCfgTargetDsn(cfg.target_postgres_dsn ?? "");
            setCfgTargetTable(cfg.target_table_name ?? "synced_work_orders");
            setCfgSlackUrl(cfg.slack_alert_webhook_url ?? "");
            setCfgMonthlyQuota(String(cfg.monthly_event_quota ?? 10000));
          }
          if (role === "admin") {
            const keys = await fetchTenantApiKeys(ctx, signal);
            setApiKeys(keys);
          } else {
            setApiKeys([]);
          }
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setBanner({
          kind: "error",
          text: err instanceof Error ? err.message : "Failed to load control plane data.",
        });
      } finally {
        if (activeAbortRef.current === controller) {
          setIsSyncing(false);
        }
      }
    },
    [session, activeTab, tenantId, role, bearerToken]
  );

  useEffect(() => {
    if (!session) return;
    void refreshActiveView(activeTab);
    return () => {
      activeAbortRef.current?.abort();
    };
  }, [session, refreshActiveView, activeTab]);

  const ctx: OperatorHeaders = { tenantId, role, bearerToken };

  function openIngestModal(preset: "hitl" | "routine" | "drift") {
    const stamp = Date.now();
    const presets: Record<"hitl" | "routine" | "drift", Record<string, unknown>> = {
      hitl: {
        idempotency_key: `ui-hitl-${stamp}`,
        device_id: "zebra-tc52-01",
        site_code: "BLR-WH-01",
        raw_notes: "URGENT shortage SKU-90210 worth ₹75,000; mgr Priya Nair at +91-9876543210.",
        payload: { sku: "SKU-90210", quantity: 12 },
      },
      routine: {
        idempotency_key: `ui-routine-${stamp}`,
        device_id: "zebra-tc52-04",
        site_code: "DEL-DC-03",
        raw_notes: "Routine barcode audit verified normal at bay 4.",
        payload: { sku: "SKU-44102", quantity: 1 },
      },
      drift: {
        idempotency_key: `ui-drift-${stamp}`,
        device_id: "legacy-as400-01",
        raw_notes: "Missing site_code from legacy export",
        payload: { quantity: -4 },
      },
    };
    setIngestDraft(JSON.stringify(presets[preset], null, 2));
    setShowIngestModal(true);
  }

  async function handleSendIngest() {
    try {
      const parsed = JSON.parse(ingestDraft) as Record<string, unknown>;
      const res = await ingestRawEvent(ctx, parsed);
      setShowIngestModal(false);
      setBanner({
        kind: "info",
        text:
          res.status === "quarantined"
            ? `Schema drift captured in Quarantine #${res.quarantine_id}.`
            : `Event ${formatStatusLabel(res.status)}: ${res.idempotency_key}.`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to send event.",
      });
    }
  }

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    if (!searchQuery.trim()) {
      setSearchHits(null);
      return;
    }
    try {
      setBanner(null);
      const res = await runHybridSearch(ctx, searchQuery.trim());
      setSearchHits(res.hits);
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Search failed.",
      });
    }
  }

  async function handleExtract(eventId: number, force: boolean = false) {
    try {
      setExtractingEventId(eventId);
      const insight = await extractEvent(ctx, eventId, force);
      setSelectedInsight(insight);
      setBanner({
        kind: "info",
        text: `Event #${eventId} extracted — ${formatStatusLabel(insight.review_status)} (${(insight.confidence_score * 100).toFixed(0)}% confidence).`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Extraction failed.",
      });
    } finally {
      setExtractingEventId(null);
    }
  }

  async function handleReplay(quarantineId: number) {
    try {
      const parsed = JSON.parse(patchDrafts[quarantineId] ?? "{}");
      await replayQuarantine(ctx, quarantineId, parsed);
      setBanner({
        kind: "info",
        text: `Quarantine #${quarantineId} patched and replayed into processed events.`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Replay failed.",
      });
    }
  }

  function handleSuggestFix(quarantineId: number) {
    try {
      const current = JSON.parse(patchDrafts[quarantineId] ?? "{}") as Record<string, unknown>;
      const patched: Record<string, unknown> =
        typeof current === "object" && current !== null && !Array.isArray(current)
          ? { ...current }
          : {};
      if (!patched.idempotency_key || typeof patched.idempotency_key !== "string") {
        patched.idempotency_key = `patched-q-${quarantineId}`;
      }
      if (!patched.device_id || typeof patched.device_id !== "string") {
        patched.device_id = "legacy-patched-01";
      }
      if (!patched.site_code || typeof patched.site_code !== "string") {
        patched.site_code = "BLR-WH-01";
      }
      if (
        typeof patched.payload !== "object" ||
        patched.payload === null ||
        Array.isArray(patched.payload)
      ) {
        patched.payload = { legacy_raw: patched.payload ?? null };
      }
      setPatchDrafts((prev) => ({ ...prev, [quarantineId]: JSON.stringify(patched, null, 2) }));
      setBanner({
        kind: "info",
        text: `Inserted missing required fields in Quarantine #${quarantineId}. Click Patch & Replay to commit.`,
      });
    } catch {
      setBanner({
        kind: "error",
        text: "Draft JSON has a syntax error; fix JSON syntax before inserting fields.",
      });
    }
  }

  async function handleDecision(insightId: number, decision: "approved" | "rejected") {
    try {
      await submitReviewDecision(ctx, insightId, decision, `Reviewed via Ops Console (${role})`);
      setBanner({
        kind: "info",
        text: `Insight #${insightId} marked ${formatStatusLabel(decision)}.`,
      });
      if (selectedInsight?.id === insightId) {
        setSelectedInsight((prev) => (prev ? { ...prev, review_status: decision } : null));
      }
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Decision failed.",
      });
    }
  }

  async function handleDispatchErp() {
    try {
      const summary = await dispatchErpOutbox(ctx);
      setBanner({
        kind: "info",
        text: `ERP dispatch complete: ${summary.synced} synced, ${summary.retried} retried (Circuit: ${formatStatusLabel(summary.circuit_state)}).`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "ERP dispatch failed.",
      });
    }
  }

  function handleAuthenticated(nextSession: DemoSession) {
    if (typeof window !== "undefined") {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(nextSession));
    }
    setSelectedInsight(null);
    setSearchHits(null);
    setRevealedRawKey(null);
    setBanner({
      kind: "info",
      text: `Signed in as ${nextSession.user.email} (${nextSession.user.tenant_id}).`,
    });
    setSession(nextSession);
  }

  function handleSignOut() {
    if (session) {
      void logoutSession({
        tenantId: session.user.tenant_id,
        role: session.user.role,
        bearerToken: session.access_token,
      });
    }
    activeAbortRef.current?.abort();
    if (typeof window !== "undefined") {
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    }
    setSelectedInsight(null);
    setSearchHits(null);
    setMetrics(null);
    setEvents([]);
    setAllInsights([]);
    setQuarantineItems([]);
    setReviewItems([]);
    setErpJobs([]);
    setApiKeys([]);
    setPatchDrafts({});
    setRevealedRawKey(null);
    setBanner(null);
    switchTab("telemetry");
    setSession(null);
  }

  async function handleBatchUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const summary = await ingestBatchFile(ctx, file);
      setBanner({
        kind: "info",
        text: `Batch upload complete: ${summary.total} rows (${summary.ingested} ingested, ${summary.duplicate_ignored} duplicate, ${summary.quarantined} quarantined, ${summary.conflicts} conflicts).`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Batch upload failed.",
      });
    }
  }

  async function handleBulkHeal() {
    try {
      const fieldRenames: Record<string, string> = {};
      if (healOldKey.trim() && healNewKey.trim()) {
        fieldRenames[healOldKey.trim()] = healNewKey.trim();
      }
      const defaultValues: Record<string, unknown> = { payload: {} };
      if (healDefaultKey.trim() && healDefaultVal.trim()) {
        defaultValues[healDefaultKey.trim()] = healDefaultVal.trim();
      }
      const summary = await bulkHealQuarantine(ctx, {
        field_renames: fieldRenames,
        default_values: defaultValues,
      });
      setBanner({
        kind: "info",
        text: `Bulk auto-heal: ${summary.replayed} of ${summary.matched} replayed (${summary.still_quarantined} still quarantined).`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Bulk auto-heal failed.",
      });
    }
  }

  async function handleSaveTenantConfig(e: FormEvent) {
    e.preventDefault();
    try {
      const updated = await updateTenantConfig(ctx, {
        display_name: cfgDisplayName.trim() || tenantId,
        auto_approve_confidence: Number(cfgConfidence),
        financial_escalation_threshold_inr: Number(cfgThresholdInr),
        llm_provider: cfgProvider,
        erp_webhook_url: cfgWebhookUrl.trim() || null,
        sink_type: cfgSinkType,
        target_postgres_dsn: cfgTargetDsn.trim() || null,
        target_table_name: cfgTargetTable.trim() || "synced_work_orders",
        slack_alert_webhook_url: cfgSlackUrl.trim() || null,
        monthly_event_quota: Number(cfgMonthlyQuota) || 10000,
      });
      setCfgSigningSecret(updated.webhook_signing_secret ?? cfgSigningSecret);
      setBanner({
        kind: "info",
        text: `Workspace extraction & sink policy saved for ${tenantId}.`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to save workspace config.",
      });
    }
  }

  async function handleActivateTemplate(templateKey: string) {
    try {
      const res = await updateTenantSchema(ctx, { template_key: templateKey });
      setActiveSchema(res.active_schema);
      setAvailableTemplates(res.available_templates);
      setBanner({
        kind: "info",
        text: `Active extraction template switched to ${res.active_schema.name}.`,
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to switch extraction template.",
      });
    }
  }

  async function handleRotateSecret() {
    try {
      const updated = await rotateWebhookSigningSecret(ctx);
      setCfgSigningSecret(updated.webhook_signing_secret);
      setBanner({
        kind: "info",
        text: "Webhook HMAC-SHA256 signing secret rotated.",
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to rotate signing secret.",
      });
    }
  }

  async function handleSendTestAlert() {
    try {
      const res = await sendTestHitlAlert(ctx);
      setBanner({
        kind: res.delivered ? "info" : "error",
        text: res.detail,
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to send test alert.",
      });
    }
  }

  async function handleCreateApiKey(e: FormEvent) {
    e.preventDefault();
    if (!newKeyLabel.trim()) return;
    try {
      const created = await createTenantApiKey(ctx, newKeyLabel.trim(), newKeyRole);
      setRevealedRawKey(created.api_key);
      setNewKeyLabel("");
      setBanner({
        kind: "info",
        text: `API key '${created.record.label}' created. Copy it now—it will not be shown again.`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to create API key.",
      });
    }
  }

  async function handleRevokeApiKey(keyId: number) {
    try {
      await revokeTenantApiKey(ctx, keyId);
      setBanner({
        kind: "info",
        text: `API key #${keyId} revoked.`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to revoke API key.",
      });
    }
  }

  if (!session) {
    return <LoginGate onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <aside className="sidebar" aria-label="Primary Navigation">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.4"
            >
              <path d="M12 2L2 7l10 5 10-5-10-5z" />
              <path d="M2 17l10 5 10-5" />
              <path d="M2 12l10 5 10-5" />
            </svg>
          </div>
          <div>
            <p className="brand-title">Field Ops Copilot</p>
            <p className="brand-sub">ERP Sync Control Plane</p>
          </div>
        </div>

        <nav className="sidebar-nav">
          <button
            type="button"
            className={`nav-item ${activeTab === "telemetry" ? "active" : ""}`}
            onClick={() => switchTab("telemetry")}
          >
            <span className="nav-item-left">
              <NavIcon name="telemetry" />
              <span>Live Telemetry &amp; Search</span>
            </span>
            <span className="nav-pill">{metrics?.processed_events_total ?? 0}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "quarantine" ? "active" : ""}`}
            onClick={() => switchTab("quarantine")}
          >
            <span className="nav-item-left">
              <NavIcon name="quarantine" />
              <span>Dead-Letter Quarantine</span>
            </span>
            <span
              className={`nav-pill ${(metrics?.quarantined_open_total ?? 0) > 0 ? "alert" : ""}`}
            >
              {metrics?.quarantined_open_total ?? 0}
            </span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "review" ? "active" : ""}`}
            onClick={() => switchTab("review")}
          >
            <span className="nav-item-left">
              <NavIcon name="review" />
              <span>HITL Review Queue</span>
            </span>
            <span
              className={`nav-pill ${(metrics?.insights_needs_review_total ?? 0) > 0 ? "alert" : ""}`}
            >
              {metrics?.insights_needs_review_total ?? 0}
            </span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "erp" ? "active" : ""}`}
            onClick={() => switchTab("erp")}
          >
            <span className="nav-item-left">
              <NavIcon name="erp" />
              <span>ERP Sync Outbox</span>
            </span>
            <span className="nav-pill">{metrics?.erp_pending_total ?? 0}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "settings" ? "active" : ""}`}
            onClick={() => switchTab("settings")}
          >
            <span className="nav-item-left">
              <NavIcon name="settings" />
              <span>Workspace &amp; API Keys</span>
            </span>
          </button>
        </nav>

        <div className="sidebar-context">
          <div className="session-pill-card">
            <div className="metric-label" style={{ color: "#94a3b8" }}>
              Active Workspace Session
            </div>
            <div className="session-meta-email">{operatorEmail}</div>
            <div className="session-meta-sub">
              Tenant: <span className="mono">{tenantId}</span>
            </div>
            <div className="session-meta-sub">
              Role: <strong>{formatStatusLabel(role)}</strong>
            </div>
            <button
              type="button"
              style={{ marginTop: 6, width: "100%" }}
              onClick={handleSignOut}
            >
              Sign Out / Switch Workspace
            </button>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <h1 className="topbar-heading">Field Ops &amp; Legacy ERP Sync Copilot</h1>
            <span className="status-pill" aria-live="polite">
              <span className={`status-dot ${isSyncing ? "syncing" : ""}`} aria-hidden="true" />
              {isSyncing ? "Syncing…" : "JWT Active"}
            </span>
          </div>
          <div className="topbar-actions">
            <button type="button" className="primary" onClick={() => openIngestModal("hitl")}>
              + Ingest Event
            </button>
            <label className="upload-label">
              Upload CSV / JSONL
              <input
                type="file"
                accept=".csv,.jsonl,.json,.txt"
                className="sr-only-input"
                aria-label="Upload CSV or JSONL batch"
                onChange={(e) => void handleBatchUpload(e)}
              />
            </label>
            <button
              type="button"
              onClick={() => {
                setBanner(null);
                void refreshActiveView();
              }}
            >
              Refresh
            </button>
          </div>
        </header>

        <main id="main-content" className="workspace">
          {activeTab === "telemetry" && (
            <>
              {!quickstartDismissed && events.length === 0 && (
                <section className="quickstart-banner" aria-label="3-Step Workspace Quickstart">
                  <div className="panel-header" style={{ marginBottom: 4 }}>
                    <h2 style={{ margin: 0, fontSize: "0.98rem" }}>
                      Workspace Onboarding Quickstart
                    </h2>
                    <button
                      type="button"
                      onClick={() => setQuickstartDismissed(true)}
                    >
                      Dismiss
                    </button>
                  </div>
                  <div className="quickstart-steps">
                    <div className="quickstart-step">
                      <strong>1. Pick Vertical Template</strong>
                      <p className="subtitle" style={{ margin: "4px 0 8px" }}>
                        Choose Warehouse Shrinkage, Field Maintenance, or Logistics POD Exception.
                      </p>
                      <button type="button" onClick={() => switchTab("settings")}>
                        Open Templates
                      </button>
                    </div>
                    <div className="quickstart-step">
                      <strong>2. Upload CSV or Ingest Event</strong>
                      <p className="subtitle" style={{ margin: "4px 0 8px" }}>
                        Drop legacy exports or trigger a live field audit with PII + SKU cues.
                      </p>
                      <button type="button" onClick={() => openIngestModal("hitl")}>
                        Try Sample Event
                      </button>
                    </div>
                    <div className="quickstart-step">
                      <strong>3. Review HITL &amp; Sync to Sink</strong>
                      <p className="subtitle" style={{ margin: "4px 0 8px" }}>
                        Approve high-value escalations and flush verified orders to Webhook or
                        Postgres.
                      </p>
                      <button type="button" onClick={() => switchTab("erp")}>
                        View ERP Outbox
                      </button>
                    </div>
                  </div>
                </section>
              )}

              <section className="metrics-grid" aria-label="Tenant KPI Summary">
                <div className="card metric-card">
                  <div className="metric-label">Processed Events</div>
                  <div className="metric-value">{metrics?.processed_events_total ?? 0}</div>
                </div>
                <div className="card metric-card warn">
                  <div className="metric-label">Open Quarantine</div>
                  <div className="metric-value">{metrics?.quarantined_open_total ?? 0}</div>
                </div>
                <div className="card metric-card warn">
                  <div className="metric-label">Needs HITL Review</div>
                  <div className="metric-value">{metrics?.insights_needs_review_total ?? 0}</div>
                </div>
                <div className="card metric-card neutral">
                  <div className="metric-label">PII Entities Scrubbed</div>
                  <div className="metric-value">{metrics?.total_pii_redacted ?? 0}</div>
                </div>
                <div className="card metric-card ok">
                  <div className="metric-label">ERP Synced</div>
                  <div className="metric-value">{metrics?.erp_synced_total ?? 0}</div>
                </div>
              </section>

              <section className="panel">
                <div className="panel-header">
                  <h2>Hybrid Search (BM25 Lexical + Semantic RRF)</h2>
                </div>
                <form className="search-row" onSubmit={(e) => void handleSearch(e)}>
                  <input
                    name="search_query"
                    aria-label="Search events"
                    placeholder="Search SKU-90210, BLR-WH-01, or 'refrigeration malfunction'…"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                  <button type="submit" className="primary">
                    Search
                  </button>
                  {searchHits !== null && (
                    <button
                      type="button"
                      onClick={() => {
                        setSearchQuery("");
                        setSearchHits(null);
                      }}
                    >
                      Clear
                    </button>
                  )}
                </form>
                {searchHits !== null && (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Event</th>
                          <th>Site</th>
                          <th>Scores (Lex / Sem / RRF)</th>
                          <th>Redacted Snippet</th>
                        </tr>
                      </thead>
                      <tbody>
                        {searchHits.length === 0 ? (
                          <tr>
                            <td colSpan={4}>No matching events found for this tenant.</td>
                          </tr>
                        ) : (
                          searchHits.map((hit) => (
                            <tr key={hit.event_id}>
                              <td className="mono">#{hit.event_id}</td>
                              <td className="mono" translate="no">
                                {hit.site_code}
                              </td>
                              <td className="mono">
                                {hit.lexical_score.toFixed(2)} / {hit.semantic_score.toFixed(2)} /{" "}
                                <strong>{hit.rrf_score.toFixed(4)}</strong>
                              </td>
                              <td>{hit.redacted_snippet}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <div className={`split-grid ${selectedInsight ? "has-inspector" : ""}`}>
                <section className="panel">
                  <div className="panel-header">
                    <h2>Recent Processed Events ({filteredEvents.length})</h2>
                    <div className="filter-bar">
                      <select
                        aria-label="Filter by site"
                        value={siteFilter}
                        onChange={(e) => setSiteFilter(e.target.value)}
                      >
                        <option value="all">All Sites</option>
                        {uniqueSites.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="Filter by extraction status"
                        value={statusFilter}
                        onChange={(e) => setStatusFilter(e.target.value)}
                      >
                        <option value="all">All Statuses</option>
                        <option value="not_extracted">Not Extracted</option>
                        <option value="needs_review">Needs Review</option>
                        <option value="auto_approved">Auto-Approved</option>
                        <option value="approved">Approved</option>
                        <option value="rejected">Rejected</option>
                      </select>
                    </div>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>ID</th>
                          <th>Site</th>
                          <th>Captured</th>
                          <th>Notes</th>
                          <th>Status</th>
                          <th>Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredEvents.length === 0 ? (
                          <tr>
                            <td colSpan={6}>
                              <div className="empty-state">
                                No events match the active filters. Click{" "}
                                <strong>+ Ingest Event</strong> to add one.
                              </div>
                            </td>
                          </tr>
                        ) : (
                          filteredEvents.map((ev) => {
                            const existingInsight = insightByEventId.get(ev.id);
                            const isBusy = extractingEventId === ev.id;
                            const isSelected = selectedInsight?.event_id === ev.id;
                            const rawStatus = existingInsight?.review_status ?? "not_extracted";
                            return (
                              <tr key={ev.id} className={isSelected ? "selected-row" : ""}>
                                <td className="mono">#{ev.id}</td>
                                <td className="mono" translate="no">
                                  {ev.site_code}
                                </td>
                                <td className="mono">{formatTimestamp(ev.ingested_at)}</td>
                                <td className="notes-preview" title={ev.raw_notes}>
                                  {existingInsight?.redacted_notes ?? ev.raw_notes}
                                </td>
                                <td>
                                  <span
                                    className={`badge ${
                                      existingInsight ? statusBadgeClass(rawStatus) : ""
                                    }`}
                                  >
                                    {formatStatusLabel(rawStatus)}
                                  </span>
                                </td>
                                <td>
                                  {existingInsight ? (
                                    <button
                                      type="button"
                                      onClick={() => setSelectedInsight(existingInsight)}
                                    >
                                      View Insight
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      className="primary"
                                      disabled={isBusy}
                                      onClick={() => void handleExtract(ev.id)}
                                    >
                                      {isBusy ? "Extracting…" : "Extract Insight"}
                                    </button>
                                  )}
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                {selectedInsight && (
                  <aside className="insight-inspector" aria-label="Extracted Insight Inspector">
                    <div className="panel-header" style={{ marginBottom: 8 }}>
                      <div>
                        <h2>Insight #{selectedInsight.id}</h2>
                        <p className="subtitle">
                          Event #{selectedInsight.event_id} ·{" "}
                          {formatTimestamp(selectedInsight.created_at)}
                        </p>
                      </div>
                      <div className="row-actions" style={{ marginTop: 0 }}>
                        <button
                          type="button"
                          disabled={extractingEventId === selectedInsight.event_id}
                          onClick={() => void handleExtract(selectedInsight.event_id, true)}
                        >
                          {extractingEventId === selectedInsight.event_id
                            ? "Re-running…"
                            : "Re-run Extract"}
                        </button>
                        <button type="button" onClick={() => setSelectedInsight(null)}>
                          Close
                        </button>
                      </div>
                    </div>

                    <div className="row-actions" style={{ marginTop: 0 }}>
                      <span className={`badge ${statusBadgeClass(selectedInsight.review_status)}`}>
                        {formatStatusLabel(selectedInsight.review_status)}
                      </span>
                      <span
                        className={`badge ${statusBadgeClass(selectedInsight.structured_data.urgency)}`}
                      >
                        {formatStatusLabel(selectedInsight.structured_data.urgency)}
                      </span>
                      <span className="badge">
                        {formatStatusLabel(selectedInsight.structured_data.incident_category)}
                      </span>
                    </div>

                    <p style={{ margin: "12px 0" }}>
                      {renderHighlightedEvidence(
                        selectedInsight.redacted_notes,
                        selectedInsight.structured_data.evidence_spans ?? []
                      )}
                    </p>

                    <div className="inspector-grid">
                      <div>
                        <div className="metric-label">Confidence</div>
                        <div className="mono">
                          {(selectedInsight.confidence_score * 100).toFixed(0)}%
                        </div>
                      </div>
                      <div>
                        <div className="metric-label">Est. Impact</div>
                        <div className="mono">
                          {formatInr(
                            selectedInsight.structured_data.estimated_financial_impact_inr
                          )}
                        </div>
                      </div>
                      <div>
                        <div className="metric-label">SKUs</div>
                        <div className="mono" translate="no">
                          {selectedInsight.structured_data.sku_codes?.join(", ") || "None"}
                        </div>
                      </div>
                      <div>
                        <div className="metric-label">PII Scrubbed</div>
                        <div className="mono">{selectedInsight.pii_redacted_count}</div>
                      </div>
                    </div>

                    <p className="subtitle">
                      <strong>Recommended Action:</strong>{" "}
                      {selectedInsight.structured_data.recommended_action}
                    </p>
                  </aside>
                )}
              </div>
            </>
          )}

          {activeTab === "quarantine" && (
            <section className="panel">
              <div className="panel-header">
                <h2>Dead-Letter Quarantine Queue</h2>
              </div>

              <div className="bulk-heal-bar" aria-label="Bulk Auto-Heal Rules">
                <div className="metric-label">Bulk Auto-Heal Rule Bar</div>
                <p className="subtitle" style={{ margin: "2px 0 8px" }}>
                  Rename drifted legacy fields and inject safe defaults across all open
                  quarantined events for <strong>{tenantId}</strong>.
                </p>
                <div className="bulk-heal-grid">
                  <label className="field-group">
                    <span>Legacy Field Name</span>
                    <input
                      aria-label="Bulk heal rename from"
                      value={healOldKey}
                      onChange={(e) => setHealOldKey(e.target.value)}
                    />
                  </label>
                  <label className="field-group">
                    <span>Target Schema Field</span>
                    <input
                      aria-label="Bulk heal rename to"
                      value={healNewKey}
                      onChange={(e) => setHealNewKey(e.target.value)}
                    />
                  </label>
                  <label className="field-group">
                    <span>Default Field</span>
                    <input
                      aria-label="Bulk heal default key"
                      value={healDefaultKey}
                      onChange={(e) => setHealDefaultKey(e.target.value)}
                    />
                  </label>
                  <label className="field-group">
                    <span>Default Value</span>
                    <input
                      aria-label="Bulk heal default value"
                      value={healDefaultVal}
                      onChange={(e) => setHealDefaultVal(e.target.value)}
                    />
                  </label>
                  <button
                    type="button"
                    className="primary"
                    onClick={() => void handleBulkHeal()}
                  >
                    Run Bulk Auto-Heal
                  </button>
                </div>
              </div>

              {quarantineItems.length === 0 ? (
                <div className="empty-state">
                  No open quarantined payloads for tenant <strong>{tenantId}</strong>.
                </div>
              ) : (
                quarantineItems.map((item) => (
                  <div key={item.id} className="card" style={{ marginBottom: 12 }}>
                    <div
                      className="row-actions"
                      style={{ justifyContent: "space-between", marginTop: 0 }}
                    >
                      <strong>
                        Quarantine #{item.id} · {formatTimestamp(item.created_at)}
                      </strong>
                      <span className="badge warn">{formatStatusLabel(item.status)}</span>
                    </div>
                    <p className="subtitle">
                      <strong>Schema Error:</strong> {item.error_reason}
                    </p>
                    <p className="subtitle">
                      Edit the JSON payload below (or click <strong>Insert Missing Fields</strong>),
                      then click <strong>Patch &amp; Replay</strong>.
                    </p>
                    <textarea
                      className="json-editor"
                      spellCheck={false}
                      aria-label={`Quarantine JSON ${item.id}`}
                      value={patchDrafts[item.id] ?? ""}
                      onChange={(e) =>
                        setPatchDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                    />
                    <div className="row-actions">
                      <button type="button" onClick={() => handleSuggestFix(item.id)}>
                        Insert Missing Fields
                      </button>
                      <button
                        type="button"
                        className="primary"
                        onClick={() => void handleReplay(item.id)}
                      >
                        Patch &amp; Replay
                      </button>
                    </div>
                  </div>
                ))
              )}
            </section>
          )}

          {activeTab === "review" && (
            <section className="panel">
              <div className="panel-header">
                <h2>Human-in-the-Loop (HITL) Review Queue</h2>
              </div>
              {reviewItems.length === 0 ? (
                <div className="empty-state">
                  No insights awaiting review for tenant <strong>{tenantId}</strong>.
                </div>
              ) : (
                reviewItems.map((insight) => (
                  <div key={insight.id} className="card" style={{ marginBottom: 12 }}>
                    <div
                      className="row-actions"
                      style={{ justifyContent: "space-between", marginTop: 0 }}
                    >
                      <div>
                        <strong>
                          Insight #{insight.id} (Event #{insight.event_id})
                        </strong>{" "}
                        <span className="badge crit">
                          {formatStatusLabel(insight.structured_data.urgency)}
                        </span>{" "}
                        <span className="badge warn">
                          Confidence: {(insight.confidence_score * 100).toFixed(0)}%
                        </span>
                      </div>
                      <span className="badge">
                        {formatStatusLabel(insight.structured_data.incident_category)}
                      </span>
                    </div>
                    <p style={{ margin: "10px 0" }}>
                      {renderHighlightedEvidence(
                        insight.redacted_notes,
                        insight.structured_data.evidence_spans ?? []
                      )}
                    </p>
                    <div className="subtitle">
                      SKUs:{" "}
                      <span className="mono" translate="no">
                        {insight.structured_data.sku_codes?.join(", ") || "None"}
                      </span>{" "}
                      · Est. Impact:{" "}
                      <span className="mono">
                        {formatInr(insight.structured_data.estimated_financial_impact_inr)}
                      </span>{" "}
                      · PII Scrubbed: <span className="mono">{insight.pii_redacted_count}</span>
                    </div>
                    <div className="row-actions">
                      <button
                        type="button"
                        className="success"
                        onClick={() => void handleDecision(insight.id, "approved")}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => void handleDecision(insight.id, "rejected")}
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                ))
              )}
            </section>
          )}

          {activeTab === "erp" && (
            <section className="panel">
              <div className="panel-header">
                <h2>Outbound Legacy ERP Sync Outbox</h2>
                <button type="button" className="primary" onClick={() => void handleDispatchErp()}>
                  Dispatch to Legacy ERP
                </button>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Job</th>
                      <th>Event</th>
                      <th>Status</th>
                      <th>Attempts</th>
                      <th>External ERP Ref</th>
                      <th>Synced At</th>
                    </tr>
                  </thead>
                  <tbody>
                    {erpJobs.length === 0 ? (
                      <tr>
                        <td colSpan={6}>
                          <div className="empty-state">
                            No ERP sync jobs enqueued yet for tenant <strong>{tenantId}</strong>.
                          </div>
                        </td>
                      </tr>
                    ) : (
                      erpJobs.map((job) => (
                        <tr key={job.id}>
                          <td className="mono">#{job.id}</td>
                          <td className="mono">Event #{job.event_id}</td>
                          <td>
                            <span className={`badge ${statusBadgeClass(job.status)}`}>
                              {formatStatusLabel(job.status)}
                            </span>
                          </td>
                          <td className="mono">
                            {job.attempt_count}/{job.max_attempts}
                          </td>
                          <td className="mono" translate="no">
                            {job.external_erp_ref ?? "—"}
                          </td>
                          <td className="mono">{formatTimestamp(job.synced_at)}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {activeTab === "settings" && (
            <>
              <section className="panel" aria-label="Monthly Usage & Plan Quota">
                <div className="panel-header">
                  <h2>Monthly Usage &amp; Plan Quota</h2>
                  <span className="badge info">{tenantUsage?.billing_month ?? "Current"}</span>
                </div>
                <div className="subtitle">
                  Ingested:{" "}
                  <strong className="mono">
                    {tenantUsage?.events_ingested ?? 0} / {tenantUsage?.monthly_event_quota ?? 10000}
                  </strong>{" "}
                  events ({(tenantUsage?.utilization_pct ?? 0).toFixed(1)}% utilized)
                </div>
                <div className="usage-bar-track" role="progressbar" aria-label="Monthly event quota usage" aria-valuenow={Math.min(100, Math.round(tenantUsage?.utilization_pct ?? 0))} aria-valuemin={0} aria-valuemax={100}>
                  <div
                    className={`usage-bar-fill ${(tenantUsage?.utilization_pct ?? 0) >= 85 ? "warn" : ""}`}
                    style={{ width: `${Math.min(100, tenantUsage?.utilization_pct ?? 0)}%` }}
                  />
                </div>
                <div className="metrics-grid">
                  <div className="card metric-card">
                    <div className="metric-label">Events Ingested</div>
                    <div className="metric-value">{tenantUsage?.events_ingested ?? 0}</div>
                  </div>
                  <div className="card metric-card warn">
                    <div className="metric-label">Events Quarantined</div>
                    <div className="metric-value">{tenantUsage?.events_quarantined ?? 0}</div>
                  </div>
                  <div className="card metric-card neutral">
                    <div className="metric-label">AI Extractions</div>
                    <div className="metric-value">{tenantUsage?.ai_extractions ?? 0}</div>
                  </div>
                  <div className="card metric-card ok">
                    <div className="metric-label">Sink Dispatches</div>
                    <div className="metric-value">{tenantUsage?.erp_dispatches ?? 0}</div>
                  </div>
                </div>
              </section>

              <section className="panel" aria-label="Vertical Schema Template Selector">
                <div className="panel-header">
                  <h2>Vertical Schema Template Selector</h2>
                  <span className="badge ok">
                    Active: {activeSchema?.name ?? "Warehouse Shrinkage"}
                  </span>
                </div>
                <div className="template-grid">
                  {availableTemplates.map((tpl) => {
                    const isActive = activeSchema?.template_key === tpl.template_key;
                    return (
                      <div
                        key={tpl.template_key}
                        className={`template-card ${isActive ? "active" : ""}`}
                      >
                        <div>
                          <strong>{tpl.name}</strong>
                          <p className="subtitle" style={{ margin: "6px 0 0" }}>
                            {tpl.description}
                          </p>
                        </div>
                        <button
                          type="button"
                          className={isActive ? "" : "primary"}
                          disabled={isActive || role === "field_tech"}
                          onClick={() => void handleActivateTemplate(tpl.template_key)}
                        >
                          {isActive ? "Active Template" : `Activate ${tpl.name}`}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </section>

              <section className="panel">
                <div className="panel-header">
                  <h2>Workspace Policy, Outbound Sinks &amp; Slack Alerts</h2>
                </div>
                {role === "field_tech" ? (
                  <div className="inline-alert info">
                    Ops Manager or Admin role is required to view or modify tenant extraction and
                    sink rules.
                  </div>
                ) : (
                  <form onSubmit={(e) => void handleSaveTenantConfig(e)}>
                    <div className="settings-grid">
                      <label className="field-group">
                        <span>Workspace Display Name</span>
                        <input
                          aria-label="Workspace Display Name"
                          value={cfgDisplayName}
                          onChange={(e) => setCfgDisplayName(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Auto-Approve Confidence Cutoff (0.0 – 1.0)</span>
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          max="1"
                          aria-label="Auto-Approve Confidence Cutoff"
                          value={cfgConfidence}
                          onChange={(e) => setCfgConfidence(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Financial Escalation Threshold (INR)</span>
                        <input
                          type="number"
                          min="0"
                          aria-label="Financial Escalation Threshold (INR)"
                          value={cfgThresholdInr}
                          onChange={(e) => setCfgThresholdInr(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>LLM Provider</span>
                        <select
                          aria-label="LLM Provider"
                          value={cfgProvider}
                          onChange={(e) =>
                            setCfgProvider(
                              e.target.value as "heuristic" | "ollama" | "openai"
                            )
                          }
                        >
                          <option value="heuristic">Offline Heuristic (Zero Cost)</option>
                          <option value="ollama">Ollama (Self-Hosted Local LLM)</option>
                          <option value="openai">OpenAI-Compatible API</option>
                        </select>
                      </label>
                      <label className="field-group">
                        <span>Outbound ERP Sink Type</span>
                        <select
                          aria-label="Outbound ERP Sink Type"
                          value={cfgSinkType}
                          onChange={(e) =>
                            setCfgSinkType(
                              e.target.value as "webhook" | "postgres_upsert" | "mock"
                            )
                          }
                        >
                          <option value="webhook">HMAC-Signed Webhook</option>
                          <option value="postgres_upsert">Postgres Upsert Sink</option>
                          <option value="mock">Local Mock ERP Adapter</option>
                        </select>
                      </label>
                      <label className="field-group">
                        <span>Tenant ERP Webhook URL</span>
                        <input
                          type="url"
                          placeholder="https://erp.internal.corp/work-orders"
                          aria-label="Tenant ERP Webhook URL"
                          value={cfgWebhookUrl}
                          onChange={(e) => setCfgWebhookUrl(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Target Postgres DSN (for Postgres Upsert)</span>
                        <input
                          type="text"
                          placeholder="postgresql+psycopg://user:pass@db.corp:5432/erp"
                          aria-label="Target Postgres DSN"
                          value={cfgTargetDsn}
                          onChange={(e) => setCfgTargetDsn(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Target Upsert Table Name</span>
                        <input
                          type="text"
                          aria-label="Target Upsert Table Name"
                          value={cfgTargetTable}
                          onChange={(e) => setCfgTargetTable(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Slack / Teams HITL Alert Webhook URL</span>
                        <input
                          type="url"
                          placeholder="https://hooks.slack.com/services/..."
                          aria-label="Slack HITL Alert Webhook URL"
                          value={cfgSlackUrl}
                          onChange={(e) => setCfgSlackUrl(e.target.value)}
                        />
                      </label>
                      <label className="field-group">
                        <span>Monthly Event Quota</span>
                        <input
                          type="number"
                          min="100"
                          aria-label="Monthly Event Quota"
                          value={cfgMonthlyQuota}
                          onChange={(e) => setCfgMonthlyQuota(e.target.value)}
                        />
                      </label>
                    </div>

                    {cfgSigningSecret && (
                      <div className="inline-alert info" style={{ marginTop: 12 }}>
                        <div className="secret-row">
                          <strong>HMAC-SHA256 Secret (X-FieldOps-Signature):</strong>
                          <span className="mono">{cfgSigningSecret}</span>
                          <button type="button" onClick={() => void handleRotateSecret()}>
                            Rotate Secret
                          </button>
                        </div>
                      </div>
                    )}

                    <div className="row-actions">
                      <button type="submit" className="primary">
                        Save Workspace Policy
                      </button>
                      <button type="button" onClick={() => void handleSendTestAlert()}>
                        Send Test Alert
                      </button>
                    </div>
                  </form>
                )}
              </section>

              <section className="panel">
                <div className="panel-header">
                  <h2>Scoped Ingestion &amp; ERP API Keys</h2>
                </div>
                {role !== "admin" ? (
                  <div className="inline-alert info">
                    Admin role required to mint or revoke machine-to-machine{" "}
                    <span className="mono">X-API-Key</span> credentials.
                  </div>
                ) : (
                  <>
                    <form
                      className="search-row"
                      style={{ marginBottom: 14 }}
                      onSubmit={(e) => void handleCreateApiKey(e)}
                    >
                      <input
                        placeholder="Key label (e.g. Zebra Scanner Fleet)"
                        aria-label="New API key label"
                        value={newKeyLabel}
                        onChange={(e) => setNewKeyLabel(e.target.value)}
                      />
                      <select
                        aria-label="New API key role"
                        value={newKeyRole}
                        onChange={(e) => setNewKeyRole(e.target.value as OperatorRole)}
                      >
                        <option value="field_tech">Field Technician</option>
                        <option value="ops_manager">Ops Manager</option>
                        <option value="admin">Admin</option>
                      </select>
                      <button type="submit" className="primary">
                        Generate API Key
                      </button>
                    </form>

                    {revealedRawKey && (
                      <div className="inline-alert info">
                        <strong>New API Key (copy once):</strong>{" "}
                        <span className="mono">{revealedRawKey}</span>
                      </div>
                    )}

                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Label</th>
                            <th>Prefix</th>
                            <th>Role</th>
                            <th>Status</th>
                            <th>Created</th>
                            <th>Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {apiKeys.length === 0 ? (
                            <tr>
                              <td colSpan={6}>
                                <div className="empty-state">
                                  No API keys provisioned for tenant <strong>{tenantId}</strong>.
                                </div>
                              </td>
                            </tr>
                          ) : (
                            apiKeys.map((k) => (
                              <tr key={k.id}>
                                <td>{k.label}</td>
                                <td className="mono">{k.key_prefix}…</td>
                                <td>{formatStatusLabel(k.role)}</td>
                                <td>
                                  <span className={`badge ${k.is_active ? "ok" : "crit"}`}>
                                    {k.is_active ? "Active" : "Revoked"}
                                  </span>
                                </td>
                                <td className="mono">{formatTimestamp(k.created_at)}</td>
                                <td>
                                  {k.is_active && (
                                    <button
                                      type="button"
                                      className="danger"
                                      onClick={() => void handleRevokeApiKey(k.id)}
                                    >
                                      Revoke
                                    </button>
                                  )}
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </section>
            </>
          )}
        </main>
      </div>

      {showIngestModal && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Ingest Test Event"
        >
          <div className="modal">
            <div className="panel-header">
              <h2>Ingest Test Event</h2>
              <button type="button" onClick={() => setShowIngestModal(false)}>
                Close
              </button>
            </div>
            <div className="row-actions" style={{ marginTop: 0, marginBottom: 8 }}>
              <button type="button" onClick={() => openIngestModal("hitl")}>
                Preset: High-Value + PII
              </button>
              <button type="button" onClick={() => openIngestModal("routine")}>
                Preset: Routine Audit
              </button>
              <button type="button" onClick={() => openIngestModal("drift")}>
                Preset: Schema Drift (202)
              </button>
            </div>
            <textarea
              className="json-editor"
              spellCheck={false}
              aria-label="Test event JSON payload"
              value={ingestDraft}
              onChange={(e) => setIngestDraft(e.target.value)}
            />
            <div className="row-actions">
              <button type="button" className="primary" onClick={() => void handleSendIngest()}>
                Send Event
              </button>
            </div>
          </div>
        </div>
      )}

      {banner && (
        <div className={`toast ${banner.kind}`} role="status" aria-live="polite">
          <span>{banner.text}</span>
          <button
            type="button"
            className="toast-close"
            aria-label="Dismiss notification"
            onClick={() => setBanner(null)}
          >
            ×
          </button>
        </div>
      )}
    </div>
  );
}
