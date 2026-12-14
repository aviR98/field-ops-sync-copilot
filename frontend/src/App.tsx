import { ChangeEvent, FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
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
import { ErpOutboxView } from "./components/ErpOutboxView.tsx";
import { HelpView } from "./components/HelpView.tsx";
import { IngestModal } from "./components/IngestModal.tsx";
import { InsightDrawer } from "./components/InsightDrawer.tsx";
import { QuarantineDrawer } from "./components/QuarantineDrawer.tsx";
import { QuarantineView } from "./components/QuarantineView.tsx";
import { ReviewQueueView } from "./components/ReviewQueueView.tsx";
import { SettingsView } from "./components/SettingsView.tsx";
import { ActiveTab, Sidebar } from "./components/Sidebar.tsx";
import { TelemetryView } from "./components/TelemetryView.tsx";
import { Topbar } from "./components/Topbar.tsx";
import { formatStatusLabel } from "./formatters.ts";
import { cn } from "./lib/utils.ts";

const VALID_TABS: readonly ActiveTab[] = [
  "telemetry",
  "quarantine",
  "review",
  "erp",
  "settings",
  "help",
];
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

export default function App() {
  const [session, setSession] = useState<DemoSession | null>(loadStoredSession);
  const [activeTab, setActiveTab] = useState<ActiveTab>(readInitialTab);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);

  const tenantId = session?.user.tenant_id ?? "default_tenant";
  const role: OperatorRole = session?.user.role ?? "ops_manager";
  const bearerToken = session?.access_token ?? "";
  const operatorEmail = session?.user.email ?? "";
  const effectiveTab: ActiveTab =
    role === "field_tech" && (activeTab === "quarantine" || activeTab === "erp")
      ? "telemetry"
      : activeTab;

  const [metrics, setMetrics] = useState<TenantMetrics | null>(null);
  const [events, setEvents] = useState<ProcessedEventRecord[]>([]);
  const [allInsights, setAllInsights] = useState<ExtractedInsightRecord[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<number | null>(null);
  const [extractingEventId, setExtractingEventId] = useState<number | null>(null);

  const [siteFilter, setSiteFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<HybridSearchHit[] | null>(null);

  const [quarantineItems, setQuarantineItems] = useState<QuarantinedEventRecord[]>([]);
  const [selectedQuarantineId, setSelectedQuarantineId] = useState<number | null>(null);
  const [patchDrafts, setPatchDrafts] = useState<Record<number, string>>({});
  const [healOldKey, setHealOldKey] = useState("warehouse_id");
  const [healNewKey, setHealNewKey] = useState("site_code");
  const [healDefaultKey, setHealDefaultKey] = useState("site_code");
  const [healDefaultVal, setHealDefaultVal] = useState("BLR-WH-01");
  const [isBulkHealing, setIsBulkHealing] = useState(false);

  const [reviewItems, setReviewItems] = useState<ExtractedInsightRecord[]>([]);
  const [erpJobs, setErpJobs] = useState<ErpSyncJobRecord[]>([]);

  const [cfgDisplayName, setCfgDisplayName] = useState("");
  const [cfgConfidence, setCfgConfidence] = useState("0.85");
  const [cfgThresholdInr, setCfgThresholdInr] = useState("50000");
  const [cfgProvider, setCfgProvider] = useState<"heuristic" | "ollama" | "openai">("heuristic");
  const [cfgWebhookUrl, setCfgWebhookUrl] = useState("");
  const [cfgSinkType, setCfgSinkType] = useState<"webhook" | "postgres_upsert" | "mock">(
    "webhook"
  );
  const [cfgSigningSecret, setCfgSigningSecret] = useState("");
  const [revealedSigningSecret, setRevealedSigningSecret] = useState<string | null>(null);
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
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [showIngestModal, setShowIngestModal] = useState(false);
  const [ingestDraft, setIngestDraft] = useState("");

  const activeAbortRef = useRef<AbortController | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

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

  const selectedEvent = useMemo(
    () => events.find((ev) => ev.id === selectedEventId) ?? null,
    [events, selectedEventId]
  );

  const selectedEventInsight = useMemo(
    () => (selectedEvent ? insightByEventId.get(selectedEvent.id) ?? null : null),
    [selectedEvent, insightByEventId]
  );

  const selectedQuarantineItem = useMemo(
    () => quarantineItems.find((item) => item.id === selectedQuarantineId) ?? null,
    [quarantineItems, selectedQuarantineId]
  );

  const switchTab = useCallback((tab: ActiveTab) => {
    setActiveTab(tab);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", tab);
      window.history.replaceState({}, "", url.toString());
    }
  }, []);

  const triggerQuickSearch = useCallback(() => {
    switchTab("telemetry");
    window.setTimeout(() => {
      searchInputRef.current?.focus();
    }, 30);
  }, [switchTab]);

  useEffect(() => {
    if (!session) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        triggerQuickSearch();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [session, triggerQuickSearch]);

  // Fetch only /metrics + data needed for the currently visible tab (with AbortController).
  const refreshActiveView = useCallback(
    async (targetTab: ActiveTab = effectiveTab) => {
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
          const [m, q] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchQuarantine(ctx, signal),
          ]);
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
          const [m, rq, cfg] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchReviewQueue(ctx, "needs_review", signal),
            role === "ops_manager" || role === "admin"
              ? fetchTenantConfig(ctx, signal)
              : Promise.resolve(null),
          ]);
          setMetrics(m);
          setReviewItems(rq.items);
          if (cfg) {
            setCfgConfidence(String(cfg.auto_approve_confidence));
            setCfgThresholdInr(String(cfg.financial_escalation_threshold_inr));
          }
        } else if (targetTab === "erp") {
          const [m, erp] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchErpOutbox(ctx, signal),
          ]);
          setMetrics(m);
          setErpJobs(erp.items);
        } else if (targetTab === "help") {
          const m = await fetchMetrics(ctx, signal);
          setMetrics(m);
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
        if (err instanceof Error && err.message.startsWith("HTTP 401:")) {
          if (typeof window !== "undefined") {
            window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
            window.localStorage.removeItem(SESSION_STORAGE_KEY);
          }
          setSessionNotice(
            "Your session expired or the backend restarted. Please sign in again."
          );
          setSession(null);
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
    void refreshActiveView(effectiveTab);
    return () => {
      activeAbortRef.current?.abort();
    };
  }, [session, refreshActiveView, effectiveTab]);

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
      setSelectedEventId(eventId);
      const insight = await extractEvent(ctx, eventId, force);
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
      setSelectedQuarantineId(null);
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
    if (
      nextSession.user.role === "field_tech" &&
      (activeTab === "quarantine" || activeTab === "erp")
    ) {
      switchTab("telemetry");
    }
    setSelectedEventId(null);
    setSelectedQuarantineId(null);
    setSearchHits(null);
    setRevealedRawKey(null);
    setSessionNotice(null);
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
    setSelectedEventId(null);
    setSelectedQuarantineId(null);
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
    setRevealedSigningSecret(null);
    setBanner(null);
    setSessionNotice(null);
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
    setIsBulkHealing(true);
    try {
      const fieldRenames: Record<string, string> = {};
      if (healOldKey.trim() && healNewKey.trim()) {
        fieldRenames[healOldKey.trim()] = healNewKey.trim();
      }
      const defaultValues: Record<string, unknown> = { payload: {} };
      if (healDefaultKey.trim() && healDefaultVal.trim()) {
        defaultValues[healDefaultKey.trim()] = healDefaultVal.trim();
      }

      const batchLimit = 2000;
      let totalMatched = 0;
      let totalReplayed = 0;
      let lastStillQuarantined = 0;

      for (let round = 0; round < 5; round += 1) {
        const summary = await bulkHealQuarantine(ctx, {
          field_renames: fieldRenames,
          default_values: defaultValues,
          limit: batchLimit,
        });
        totalMatched += summary.matched;
        totalReplayed += summary.replayed;
        lastStillQuarantined = summary.still_quarantined;
        if (summary.matched < batchLimit || summary.replayed === 0 || summary.still_quarantined > 0) {
          break;
        }
      }

      setSelectedQuarantineId(null);
      setBanner({
        kind: "info",
        text: `Bulk auto-heal: ${totalReplayed} of ${totalMatched} replayed (${lastStillQuarantined} still quarantined).`,
      });
      await refreshActiveView();
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Bulk auto-heal failed.",
      });
    } finally {
      setIsBulkHealing(false);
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
      if (updated.revealed_webhook_signing_secret) {
        setRevealedSigningSecret(updated.revealed_webhook_signing_secret);
      }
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
      setRevealedSigningSecret(updated.revealed_webhook_signing_secret ?? null);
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
    return (
      <LoginGate
        onAuthenticated={handleAuthenticated}
        sessionNotice={sessionNotice}
      />
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-zinc-50 text-zinc-900 lg:flex-row">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <Sidebar
        activeTab={effectiveTab}
        onSelectTab={switchTab}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        tenantId={tenantId}
        role={role}
        operatorEmail={operatorEmail}
        metrics={metrics}
        isSyncing={isSyncing}
        onTriggerQuickSearch={triggerQuickSearch}
        onSignOut={handleSignOut}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          activeTab={effectiveTab}
          tenantId={tenantId}
          role={role}
          isSyncing={isSyncing}
          onTriggerQuickSearch={triggerQuickSearch}
          onOpenIngest={() => openIngestModal("hitl")}
          onUploadBatch={(e) => void handleBatchUpload(e)}
          onRefresh={() => {
            setBanner(null);
            void refreshActiveView();
          }}
          onSignOut={handleSignOut}
        />

        <main id="main-content" className="mx-auto w-full max-w-7xl flex-1 p-5 sm:p-6">
          {effectiveTab === "telemetry" && (
            <TelemetryView
              role={role}
              metrics={metrics}
              events={events}
              filteredEvents={filteredEvents}
              insightByEventId={insightByEventId}
              uniqueSites={uniqueSites}
              siteFilter={siteFilter}
              statusFilter={statusFilter}
              onSiteFilterChange={setSiteFilter}
              onStatusFilterChange={setStatusFilter}
              searchQuery={searchQuery}
              onSearchQueryChange={setSearchQuery}
              onSubmitSearch={(e) => void handleSearch(e)}
              onClearSearch={() => {
                setSearchQuery("");
                setSearchHits(null);
              }}
              searchHits={searchHits}
              searchInputRef={searchInputRef}
              isSyncing={isSyncing}
              extractingEventId={extractingEventId}
              selectedEventId={selectedEventId}
              onSelectEvent={(ev) => setSelectedEventId(ev.id)}
              onExtractEvent={(eventId) => void handleExtract(eventId)}
              quickstartDismissed={quickstartDismissed}
              onDismissQuickstart={() => setQuickstartDismissed(true)}
              onSwitchTab={switchTab}
              onOpenIngestHitl={() => openIngestModal("hitl")}
            />
          )}

          {effectiveTab === "quarantine" && (
            <QuarantineView
              tenantId={tenantId}
              items={quarantineItems}
              isSyncing={isSyncing}
              selectedId={selectedQuarantineId}
              onSelectItem={(item) => setSelectedQuarantineId(item.id)}
              healOldKey={healOldKey}
              healNewKey={healNewKey}
              healDefaultKey={healDefaultKey}
              healDefaultVal={healDefaultVal}
              onHealOldKeyChange={setHealOldKey}
              onHealNewKeyChange={setHealNewKey}
              onHealDefaultKeyChange={setHealDefaultKey}
              onHealDefaultValChange={setHealDefaultVal}
              isBulkHealing={isBulkHealing}
              onBulkHeal={() => void handleBulkHeal()}
            />
          )}

          {effectiveTab === "review" && (
            <ReviewQueueView
              tenantId={tenantId}
              role={role}
              items={reviewItems}
              confidenceCutoff={Number(cfgConfidence) || 0.85}
              financialThresholdInr={Number(cfgThresholdInr) || 50000}
              onDecision={(id, decision) => void handleDecision(id, decision)}
            />
          )}

          {effectiveTab === "erp" && (
            <ErpOutboxView
              tenantId={tenantId}
              jobs={erpJobs}
              isSyncing={isSyncing}
              onDispatchErp={() => void handleDispatchErp()}
            />
          )}

          {effectiveTab === "settings" && (
            <SettingsView
              tenantId={tenantId}
              role={role}
              tenantUsage={tenantUsage}
              activeSchema={activeSchema}
              availableTemplates={availableTemplates}
              onActivateTemplate={(key) => void handleActivateTemplate(key)}
              cfgDisplayName={cfgDisplayName}
              cfgConfidence={cfgConfidence}
              cfgThresholdInr={cfgThresholdInr}
              cfgProvider={cfgProvider}
              cfgSinkType={cfgSinkType}
              cfgWebhookUrl={cfgWebhookUrl}
              cfgTargetDsn={cfgTargetDsn}
              cfgTargetTable={cfgTargetTable}
              cfgSlackUrl={cfgSlackUrl}
              cfgMonthlyQuota={cfgMonthlyQuota}
              cfgSigningSecret={cfgSigningSecret}
              revealedSigningSecret={revealedSigningSecret}
              onCfgDisplayNameChange={setCfgDisplayName}
              onCfgConfidenceChange={setCfgConfidence}
              onCfgThresholdInrChange={setCfgThresholdInr}
              onCfgProviderChange={setCfgProvider}
              onCfgSinkTypeChange={setCfgSinkType}
              onCfgWebhookUrlChange={setCfgWebhookUrl}
              onCfgTargetDsnChange={setCfgTargetDsn}
              onCfgTargetTableChange={setCfgTargetTable}
              onCfgSlackUrlChange={setCfgSlackUrl}
              onCfgMonthlyQuotaChange={setCfgMonthlyQuota}
              onSaveConfig={(e) => void handleSaveTenantConfig(e)}
              onRotateSecret={() => void handleRotateSecret()}
              onSendTestAlert={() => void handleSendTestAlert()}
              apiKeys={apiKeys}
              newKeyLabel={newKeyLabel}
              newKeyRole={newKeyRole}
              revealedRawKey={revealedRawKey}
              onNewKeyLabelChange={setNewKeyLabel}
              onNewKeyRoleChange={setNewKeyRole}
              onCreateApiKey={(e) => void handleCreateApiKey(e)}
              onRevokeApiKey={(id) => void handleRevokeApiKey(id)}
            />
          )}

          {effectiveTab === "help" && (
            <HelpView
              tenantId={tenantId}
              role={role}
              operatorEmail={operatorEmail}
              onNavigateTab={switchTab}
            />
          )}
        </main>
      </div>

      <InsightDrawer
        role={role}
        event={selectedEvent}
        insight={selectedEventInsight}
        extracting={selectedEvent !== null && extractingEventId === selectedEvent.id}
        onClose={() => setSelectedEventId(null)}
        onExtract={(eventId, force) => void handleExtract(eventId, force)}
        onDispatchErp={() => void handleDispatchErp()}
      />

      <QuarantineDrawer
        item={selectedQuarantineItem}
        draftJson={selectedQuarantineItem ? patchDrafts[selectedQuarantineItem.id] ?? "" : ""}
        onDraftChange={(val) => {
          if (selectedQuarantineItem) {
            setPatchDrafts((prev) => ({ ...prev, [selectedQuarantineItem.id]: val }));
          }
        }}
        onSuggestFix={(id) => handleSuggestFix(id)}
        onReplay={(id) => void handleReplay(id)}
        onClose={() => setSelectedQuarantineId(null)}
      />

      <IngestModal
        open={showIngestModal}
        draft={ingestDraft}
        onDraftChange={setIngestDraft}
        onSelectPreset={openIngestModal}
        onSend={() => void handleSendIngest()}
        onClose={() => setShowIngestModal(false)}
      />

      {banner && (
        <div
          role="status"
          aria-live="polite"
          className={cn(
            "fixed bottom-5 right-5 z-50 flex max-w-md items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-xs font-medium shadow-lg",
            banner.kind === "error"
              ? "border-rose-700 bg-rose-700 text-white"
              : "border-zinc-800 bg-zinc-900 text-zinc-50"
          )}
        >
          <span>{banner.text}</span>
          <button
            type="button"
            aria-label="Dismiss notification"
            onClick={() => setBanner(null)}
            className="rounded p-0.5 text-current/70 hover:text-current cursor-pointer"
          >
            <X className="h-3.5 w-3.5" strokeWidth={1.75} />
          </button>
        </div>
      )}
    </div>
  );
}
