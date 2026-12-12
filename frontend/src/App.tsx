import { FormEvent, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ErpSyncJobRecord,
  ExtractedInsightRecord,
  HybridSearchHit,
  OperatorHeaders,
  OperatorRole,
  ProcessedEventRecord,
  QuarantinedEventRecord,
  TenantMetrics,
  dispatchErpOutbox,
  extractEvent,
  fetchErpOutbox,
  fetchEvents,
  fetchMetrics,
  fetchQuarantine,
  fetchReviewQueue,
  ingestRawEvent,
  mintDevToken,
  replayQuarantine,
  runHybridSearch,
  submitReviewDecision,
} from "./api.ts";
import { formatInr, formatStatusLabel, formatTimestamp } from "./formatters.ts";

type ActiveTab = "telemetry" | "quarantine" | "review" | "erp";

const VALID_TABS: readonly ActiveTab[] = ["telemetry", "quarantine", "review", "erp"];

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
  const [activeTab, setActiveTab] = useState<ActiveTab>(readInitialTab);
  const [tenantInput, setTenantInput] = useState("default_tenant");
  const [tenantId, setTenantId] = useState("default_tenant");
  const [role, setRole] = useState<OperatorRole>("ops_manager");
  const [bearerToken, setBearerToken] = useState("");
  const [isSyncing, setIsSyncing] = useState(false);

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

  const [reviewItems, setReviewItems] = useState<ExtractedInsightRecord[]>([]);
  const [erpJobs, setErpJobs] = useState<ErpSyncJobRecord[]>([]);
  const [banner, setBanner] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const [showIngestModal, setShowIngestModal] = useState(false);
  const [ingestDraft, setIngestDraft] = useState("");

  const activeAbortRef = useRef<AbortController | null>(null);

  // Debounce tenant ID edits so typing doesn't trigger per-keystroke API storms.
  useEffect(() => {
    const trimmed = tenantInput.trim() || "default_tenant";
    if (trimmed === tenantId) return;
    const timer = window.setTimeout(() => {
      setTenantId(trimmed);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [tenantInput, tenantId]);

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
        } else {
          const [m, erp] = await Promise.all([
            fetchMetrics(ctx, signal),
            fetchErpOutbox(ctx, signal),
          ]);
          setMetrics(m);
          setErpJobs(erp.items);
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
    [activeTab, tenantId, role, bearerToken]
  );

  useEffect(() => {
    void refreshActiveView(activeTab);
    return () => {
      activeAbortRef.current?.abort();
    };
  }, [refreshActiveView, activeTab]);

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

  async function handleMintJwt() {
    try {
      const res = await mintDevToken(ctx);
      setBearerToken(res.access_token);
      setBanner({
        kind: "info",
        text: `Signed JWT active for ${tenantId} (${formatStatusLabel(role)}).`,
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to mint dev JWT.",
      });
    }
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
        </nav>

        <div className="sidebar-context">
          <label>
            Tenant ID
            <input
              name="tenant_id"
              spellCheck={false}
              autoComplete="off"
              value={tenantInput}
              onChange={(e) => setTenantInput(e.target.value)}
              aria-label="Tenant ID"
            />
          </label>
          <label>
            Operator Role
            <select
              name="operator_role"
              value={role}
              onChange={(e) => setRole(e.target.value as OperatorRole)}
              aria-label="Operator Role"
            >
              <option value="field_tech">Field Technician</option>
              <option value="ops_manager">Ops Manager</option>
              <option value="admin">Admin</option>
            </select>
          </label>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <h1 className="topbar-heading">Field Ops &amp; Legacy ERP Sync Copilot</h1>
            <span className="status-pill" aria-live="polite">
              <span className={`status-dot ${isSyncing ? "syncing" : ""}`} aria-hidden="true" />
              {isSyncing ? "Syncing…" : "Live"}
            </span>
          </div>
          <div className="topbar-actions">
            <button type="button" className="primary" onClick={() => openIngestModal("hitl")}>
              + Ingest Event
            </button>
            <button type="button" onClick={() => void handleMintJwt()}>
              {bearerToken ? "JWT Active" : "Use JWT"}
            </button>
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
