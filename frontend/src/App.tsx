import { FormEvent, ReactNode, useCallback, useEffect, useMemo, useState } from "react";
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
  mintDevToken,
  replayQuarantine,
  runHybridSearch,
  submitReviewDecision,
} from "./api.ts";

type ActiveTab = "telemetry" | "quarantine" | "review" | "erp";

function renderHighlightedEvidence(text: string, spans: string[]): ReactNode {
  const validSpans = spans.filter((s) => s.length > 0 && text.includes(s));
  if (validSpans.length === 0) {
    return text;
  }
  const primary = validSpans[0];
  const idx = text.indexOf(primary);
  if (idx === -1) {
    return text;
  }
  return (
    <>
      {text.slice(0, idx)}
      <mark className="evidence-highlight">{primary}</mark>
      {text.slice(idx + primary.length)}
    </>
  );
}

function statusBadgeClass(status: string): string {
  if (status === "auto_approved" || status === "approved" || status === "synced") {
    return "ok";
  }
  if (status === "needs_review" || status === "quarantined" || status === "pending") {
    return "warn";
  }
  if (status === "rejected" || status === "failed" || status === "critical") {
    return "crit";
  }
  return "info";
}

export default function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("telemetry");
  const [tenantId, setTenantId] = useState("default_tenant");
  const [role, setRole] = useState<OperatorRole>("ops_manager");
  const [bearerToken, setBearerToken] = useState("");

  const [metrics, setMetrics] = useState<TenantMetrics | null>(null);
  const [events, setEvents] = useState<ProcessedEventRecord[]>([]);
  const [allInsights, setAllInsights] = useState<ExtractedInsightRecord[]>([]);
  const [selectedInsight, setSelectedInsight] = useState<ExtractedInsightRecord | null>(null);
  const [extractingEventId, setExtractingEventId] = useState<number | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<HybridSearchHit[] | null>(null);

  const [quarantineItems, setQuarantineItems] = useState<QuarantinedEventRecord[]>([]);
  const [patchDrafts, setPatchDrafts] = useState<Record<number, string>>({});

  const [reviewItems, setReviewItems] = useState<ExtractedInsightRecord[]>([]);
  const [erpJobs, setErpJobs] = useState<ErpSyncJobRecord[]>([]);
  const [banner, setBanner] = useState<{ kind: "info" | "error"; text: string } | null>(null);

  const insightByEventId = useMemo(() => {
    const map = new Map<number, ExtractedInsightRecord>();
    for (const item of allInsights) {
      map.set(item.event_id, item);
    }
    return map;
  }, [allInsights]);

  const refreshAll = useCallback(async () => {
    const ctx: OperatorHeaders = { tenantId, role, bearerToken };
    try {
      setBanner((prev) => (prev?.kind === "error" ? null : prev));
      const [m, ev, q, rq, allIns, erp] = await Promise.all([
        fetchMetrics(ctx),
        fetchEvents(ctx),
        fetchQuarantine(ctx),
        fetchReviewQueue(ctx, "needs_review"),
        fetchReviewQueue(ctx, "all"),
        fetchErpOutbox(ctx),
      ]);
      setMetrics(m);
      setEvents(ev.items);
      setQuarantineItems(q.items);
      setReviewItems(rq.items);
      setAllInsights(allIns.items);
      setErpJobs(erp.items);
      setPatchDrafts((prev) => {
        const next = { ...prev };
        for (const item of q.items) {
          if (!(item.id in next)) {
            next[item.id] = JSON.stringify(item.raw_payload, null, 2);
          }
        }
        return next;
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to load control plane data.",
      });
    }
  }, [tenantId, role, bearerToken]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const ctx: OperatorHeaders = { tenantId, role, bearerToken };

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
        text: `Event #${eventId} insight -> ${insight.review_status} (${(insight.confidence_score * 100).toFixed(0)}% confidence, ${insight.pii_redacted_count} PII scrubbed).`,
      });
      await refreshAll();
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
        text: `Quarantine #${quarantineId} patched and replayed into processed_events.`,
      });
      await refreshAll();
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
        text: `Inserted missing required fields in Quarantine #${quarantineId}. Review JSON and click Patch & Replay.`,
      });
    } catch {
      setBanner({
        kind: "error",
        text: "Draft JSON is syntactically invalid; fix JSON syntax before inserting fields.",
      });
    }
  }

  async function handleDecision(insightId: number, decision: "approved" | "rejected") {
    try {
      await submitReviewDecision(ctx, insightId, decision, `Reviewed via Ops Console (${role})`);
      setBanner({
        kind: "info",
        text: `Insight #${insightId} marked ${decision}.`,
      });
      if (selectedInsight?.id === insightId) {
        setSelectedInsight((prev) => (prev ? { ...prev, review_status: decision } : null));
      }
      await refreshAll();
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
        text: `ERP dispatch complete: synced=${summary.synced}, retried=${summary.retried}, circuit=${summary.circuit_state}.`,
      });
      await refreshAll();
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
        text: `Signed JWT active for tenant=${tenantId}, role=${role}.`,
      });
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to mint dev JWT.",
      });
    }
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <h1>Field Ops &amp; Legacy ERP Sync Copilot</h1>
          <p className="subtitle">
            Idempotent Ingestion · Dead-Letter Quarantine · PII-Safe HITL &amp; ERP Outbox
          </p>
        </div>
        <div className="controls">
          <label>
            Tenant
            <input
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
              aria-label="Tenant ID"
            />
          </label>
          <label>
            Role
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as OperatorRole)}
              aria-label="Operator Role"
            >
              <option value="field_tech">field_tech</option>
              <option value="ops_manager">ops_manager</option>
              <option value="admin">admin</option>
            </select>
          </label>
          <button className="secondary" type="button" onClick={() => void handleMintJwt()}>
            {bearerToken ? "JWT Active" : "Use JWT"}
          </button>
          <button
            className="secondary"
            type="button"
            onClick={() => {
              setBanner(null);
              void refreshAll();
            }}
          >
            Refresh
          </button>
        </div>
      </header>

      <nav className="tabs">
        <button
          type="button"
          className={`tab ${activeTab === "telemetry" ? "active" : ""}`}
          onClick={() => setActiveTab("telemetry")}
        >
          Live Telemetry &amp; Hybrid Search
        </button>
        <button
          type="button"
          className={`tab ${activeTab === "quarantine" ? "active" : ""}`}
          onClick={() => setActiveTab("quarantine")}
        >
          Dead-Letter Quarantine ({metrics?.quarantined_open_total ?? 0})
        </button>
        <button
          type="button"
          className={`tab ${activeTab === "review" ? "active" : ""}`}
          onClick={() => setActiveTab("review")}
        >
          HITL Review Queue ({metrics?.insights_needs_review_total ?? 0})
        </button>
        <button
          type="button"
          className={`tab ${activeTab === "erp" ? "active" : ""}`}
          onClick={() => setActiveTab("erp")}
        >
          ERP Sync Outbox ({metrics?.erp_pending_total ?? 0})
        </button>
      </nav>

      {banner && (
        <div className={`toast ${banner.kind}`} role="status">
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

      {activeTab === "telemetry" && (
        <>
          <section className="metrics-grid">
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
            <div className="card metric-card purple">
              <div className="metric-label">PII Scrubbed</div>
              <div className="metric-value">{metrics?.total_pii_redacted ?? 0}</div>
            </div>
            <div className="card metric-card ok">
              <div className="metric-label">ERP Synced</div>
              <div className="metric-value">{metrics?.erp_synced_total ?? 0}</div>
            </div>
          </section>

          <section className="panel">
            <h2>Hybrid Search (BM25 Lexical + Semantic RRF)</h2>
            <form className="search-row" onSubmit={(e) => void handleSearch(e)}>
              <input
                placeholder="Search SKU-90210, BLR-WH-01, or 'refrigeration malfunction'..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
              <button type="submit" className="primary">
                Search
              </button>
              {searchHits !== null && (
                <button
                  type="button"
                  className="secondary"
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
                        <td colSpan={4}>No matching events for this tenant.</td>
                      </tr>
                    ) : (
                      searchHits.map((hit) => (
                        <tr key={hit.event_id}>
                          <td className="mono">#{hit.event_id}</td>
                          <td className="mono">{hit.site_code}</td>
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

          {selectedInsight && (
            <section className="insight-inspector" aria-label="Extracted Insight Inspector">
              <div className="row-actions" style={{ justifyContent: "space-between", marginTop: 0 }}>
                <div>
                  <strong>
                    Extracted Insight #{selectedInsight.id} (Event #{selectedInsight.event_id})
                  </strong>{" "}
                  <span className={`badge ${statusBadgeClass(selectedInsight.review_status)}`}>
                    {selectedInsight.review_status}
                  </span>{" "}
                  <span className={`badge ${statusBadgeClass(selectedInsight.structured_data.urgency)}`}>
                    {selectedInsight.structured_data.urgency}
                  </span>
                </div>
                <div className="row-actions" style={{ marginTop: 0 }}>
                  <button
                    type="button"
                    className="secondary"
                    disabled={extractingEventId === selectedInsight.event_id}
                    onClick={() => void handleExtract(selectedInsight.event_id, true)}
                  >
                    Re-run Extract
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setSelectedInsight(null)}
                  >
                    Close
                  </button>
                </div>
              </div>
              <p style={{ margin: "10px 0" }}>
                {renderHighlightedEvidence(
                  selectedInsight.redacted_notes,
                  selectedInsight.structured_data.evidence_spans ?? []
                )}
              </p>
              <div className="inspector-grid">
                <div>
                  <strong>Category:</strong> {selectedInsight.structured_data.incident_category}
                </div>
                <div>
                  <strong>Confidence:</strong> {(selectedInsight.confidence_score * 100).toFixed(0)}%
                </div>
                <div>
                  <strong>SKUs:</strong>{" "}
                  {selectedInsight.structured_data.sku_codes?.join(", ") || "None"}
                </div>
                <div>
                  <strong>Est. Impact:</strong> ₹
                  {selectedInsight.structured_data.estimated_financial_impact_inr ?? 0}
                </div>
                <div>
                  <strong>PII Scrubbed:</strong> {selectedInsight.pii_redacted_count}
                </div>
              </div>
              <div className="subtitle">
                <strong>Recommended Action:</strong>{" "}
                {selectedInsight.structured_data.recommended_action}
              </div>
            </section>
          )}

          <section className="panel">
            <h2>Recent Processed Events ({events.length})</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Site</th>
                    <th>Notes</th>
                    <th>Extraction Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {events.length === 0 ? (
                    <tr>
                      <td colSpan={5}>
                        No processed events yet. Send events via POST /ingest or run make demo-seed.
                      </td>
                    </tr>
                  ) : (
                    events.map((ev) => {
                      const existingInsight = insightByEventId.get(ev.id);
                      const isBusy = extractingEventId === ev.id;
                      return (
                        <tr key={ev.id}>
                          <td className="mono">#{ev.id}</td>
                          <td className="mono">{ev.site_code}</td>
                          <td className="notes-preview" title={ev.raw_notes}>
                            {existingInsight?.redacted_notes ?? ev.raw_notes}
                          </td>
                          <td>
                            {existingInsight ? (
                              <span
                                className={`badge ${statusBadgeClass(existingInsight.review_status)}`}
                              >
                                {existingInsight.review_status}
                              </span>
                            ) : (
                              <span className="badge">not_extracted</span>
                            )}
                          </td>
                          <td>
                            {existingInsight ? (
                              <button
                                type="button"
                                className="secondary"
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
                                {isBusy ? "Extracting..." : "Extract Insight"}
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
        </>
      )}

      {activeTab === "quarantine" && (
        <section className="panel">
          <h2>Dead-Letter Quarantine Queue</h2>
          {quarantineItems.length === 0 ? (
            <p>No open quarantined payloads for tenant {tenantId}.</p>
          ) : (
            quarantineItems.map((item) => (
              <div key={item.id} className="card" style={{ marginBottom: 12 }}>
                <div>
                  <strong>Quarantine #{item.id}</strong>{" "}
                  <span className="badge warn">{item.status}</span>
                </div>
                <p className="subtitle">Reason: {item.error_reason}</p>
                <p className="subtitle">
                  Fix the missing/invalid field(s) in the JSON below (or click{" "}
                  <strong>Insert Missing Fields</strong>), then click{" "}
                  <strong>Patch &amp; Replay</strong>.
                </p>
                <textarea
                  className="json-editor"
                  aria-label={`Quarantine JSON ${item.id}`}
                  value={patchDrafts[item.id] ?? ""}
                  onChange={(e) =>
                    setPatchDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))
                  }
                />
                <div className="row-actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => handleSuggestFix(item.id)}
                  >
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
          <h2>Human-in-the-Loop (HITL) Review Queue</h2>
          {reviewItems.length === 0 ? (
            <p>No insights awaiting review for tenant {tenantId}.</p>
          ) : (
            reviewItems.map((insight) => (
              <div key={insight.id} className="card" style={{ marginBottom: 12 }}>
                <div className="row-actions" style={{ justifyContent: "space-between", marginTop: 0 }}>
                  <div>
                    <strong>
                      Insight #{insight.id} (Event #{insight.event_id})
                    </strong>{" "}
                    <span className="badge crit">{insight.structured_data.urgency}</span>{" "}
                    <span className="badge warn">
                      Confidence: {(insight.confidence_score * 100).toFixed(0)}%
                    </span>
                  </div>
                  <span className="badge">{insight.structured_data.incident_category}</span>
                </div>
                <p style={{ margin: "10px 0" }}>
                  {renderHighlightedEvidence(
                    insight.redacted_notes,
                    insight.structured_data.evidence_spans ?? []
                  )}
                </p>
                <div className="subtitle">
                  SKUs: {insight.structured_data.sku_codes?.join(", ") || "None"} · Est. Impact: ₹
                  {insight.structured_data.estimated_financial_impact_inr ?? 0} · PII Scrubbed:{" "}
                  {insight.pii_redacted_count}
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
          <div className="row-actions" style={{ justifyContent: "space-between", marginTop: 0 }}>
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
                </tr>
              </thead>
              <tbody>
                {erpJobs.length === 0 ? (
                  <tr>
                    <td colSpan={5}>No ERP sync jobs enqueued yet for tenant {tenantId}.</td>
                  </tr>
                ) : (
                  erpJobs.map((job) => (
                    <tr key={job.id}>
                      <td className="mono">#{job.id}</td>
                      <td className="mono">Event #{job.event_id}</td>
                      <td>
                        <span className={`badge ${statusBadgeClass(job.status)}`}>
                          {job.status}
                        </span>
                      </td>
                      <td className="mono">
                        {job.attempt_count}/{job.max_attempts}
                      </td>
                      <td className="mono">{job.external_erp_ref ?? "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
