import { RefreshCw, Send, Sparkles } from "lucide-react";
import { ExtractedInsightRecord, OperatorRole, ProcessedEventRecord } from "../api.ts";
import { formatInr, formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { renderHighlightedEvidence } from "./evidenceHighlight.tsx";
import { Badge, statusToTone } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { CopyButton } from "./ui/CopyButton.tsx";
import { Drawer } from "./ui/Drawer.tsx";

interface InsightDrawerProps {
  role: OperatorRole;
  event: ProcessedEventRecord | null;
  insight: ExtractedInsightRecord | null;
  extracting: boolean;
  onClose: () => void;
  onExtract: (eventId: number, force: boolean) => void;
  onDispatchErp: () => void;
}

export function InsightDrawer({
  role,
  event,
  insight,
  extracting,
  onClose,
  onExtract,
  onDispatchErp,
}: InsightDrawerProps) {
  const open = event !== null;
  const confidencePct = insight ? Math.round(insight.confidence_score * 100) : 0;
  const verticalEntries = Object.entries(insight?.structured_data.vertical_attributes ?? {});

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={insight ? `Insight #${insight.id}` : event ? `Event #${event.id}` : "Event Inspector"}
      subtitle={
        event
          ? `${event.site_code} · ${event.device_id} · ${formatTimestamp(event.ingested_at)}`
          : undefined
      }
      footer={
        event && (
          <>
            {(!insight || role !== "field_tech") && (
              <Button
                variant="secondary"
                disabled={extracting}
                onClick={() => onExtract(event.id, Boolean(insight))}
              >
                {insight ? (
                  <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" strokeWidth={1.5} />
                )}
                <span>
                  {extracting
                    ? "Extracting…"
                    : insight
                      ? "Re-run Extract"
                      : "Extract Insight"}
                </span>
              </Button>
            )}
            {role !== "field_tech" &&
              insight &&
              (insight.review_status === "auto_approved" ||
                insight.review_status === "approved") && (
                <Button variant="primary" onClick={onDispatchErp}>
                  <Send className="h-3.5 w-3.5" strokeWidth={1.5} />
                  <span>Dispatch to ERP</span>
                </Button>
              )}
          </>
        )
      }
    >
      {event && (
        <div className="space-y-5">
          <div className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-3">
            <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Idempotency Key
            </div>
            <div className="mt-1 flex items-center justify-between gap-2">
              <span className="truncate font-mono text-xs text-zinc-900">
                {event.idempotency_key}
              </span>
              <CopyButton value={event.idempotency_key} label="Copy idempotency key" />
            </div>
          </div>

          {insight ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={statusToTone(insight.review_status)}>
                  {formatStatusLabel(insight.review_status)}
                </Badge>
                <Badge tone={statusToTone(insight.structured_data.urgency)}>
                  {formatStatusLabel(insight.structured_data.urgency)}
                </Badge>
                <Badge tone="neutral">
                  {formatStatusLabel(insight.structured_data.incident_category)}
                </Badge>
              </div>

              <div className="space-y-1.5">
                <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Redacted Field Notes &amp; Verbatim Evidence
                </div>
                <p className="rounded-lg border border-zinc-200/80 bg-white p-3 text-[13px] leading-relaxed text-zinc-800">
                  {renderHighlightedEvidence(
                    insight.redacted_notes,
                    insight.structured_data.evidence_spans ?? []
                  )}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-zinc-200/80 bg-white p-3">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Confidence
                  </div>
                  <div className="mt-1 flex items-baseline justify-between">
                    <span className="tabular-nums font-mono text-sm font-semibold text-zinc-900">
                      {confidencePct}%
                    </span>
                    <span className="text-[11px] text-zinc-400">Grounding verified</span>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-zinc-100">
                    <div
                      className={`h-full rounded-full ${
                        confidencePct >= 85 ? "bg-emerald-600" : "bg-amber-500"
                      }`}
                      style={{ width: `${Math.min(100, Math.max(0, confidencePct))}%` }}
                    />
                  </div>
                </div>

                <div className="rounded-lg border border-zinc-200/80 bg-white p-3">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Est. Financial Impact
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-sm font-semibold text-zinc-900">
                    {formatInr(insight.structured_data.estimated_financial_impact_inr)}
                  </div>
                  <div className="mt-1 text-[11px] text-zinc-500">
                    PII scrubbed:{" "}
                    <span className="tabular-nums font-mono">{insight.pii_redacted_count}</span>
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-zinc-200/80 bg-white p-3">
                <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Extracted SKU Codes
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  {insight.structured_data.sku_codes?.length ? (
                    insight.structured_data.sku_codes.map((sku) => (
                      <span
                        key={sku}
                        className="inline-flex items-center gap-1 rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 font-mono text-xs text-zinc-800"
                        translate="no"
                      >
                        {sku}
                        <CopyButton value={sku} label={`Copy ${sku}`} className="h-4 w-4" />
                      </span>
                    ))
                  ) : (
                    <span className="text-xs text-zinc-500">None detected</span>
                  )}
                </div>
              </div>

              {verticalEntries.length > 0 && (
                <div className="rounded-lg border border-zinc-200/80 bg-white p-3">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                      Vertical Schema Fields
                    </span>
                    <Badge tone="indigo">
                      {insight.structured_data.schema_template_key ?? "warehouse_shrinkage"}
                    </Badge>
                  </div>
                  <dl className="grid grid-cols-2 gap-2 text-xs">
                    {verticalEntries.map(([key, val]) => (
                      <div key={key} className="rounded border border-zinc-100 bg-zinc-50/70 p-2">
                        <dt className="font-mono text-[10px] uppercase text-zinc-500">{key}</dt>
                        <dd className="mt-0.5 truncate font-mono text-zinc-900">
                          {Array.isArray(val)
                            ? val.join(", ") || "—"
                            : val === null || val === undefined || val === ""
                              ? "—"
                              : String(val)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}

              <div className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-3">
                <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Recommended Action
                </div>
                <p className="mt-1 text-[13px] font-medium text-zinc-900">
                  {insight.structured_data.recommended_action}
                </p>
              </div>
            </>
          ) : (
            <div className="space-y-3">
              <Badge tone="neutral">Not Extracted</Badge>
              <div className="rounded-lg border border-zinc-200/80 bg-white p-3">
                <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Captured Field Notes
                </div>
                <p className="mt-1 text-[13px] text-zinc-800">{event.raw_notes || "No notes."}</p>
              </div>
              <p className="text-xs text-zinc-500">
                Click <strong>Extract Insight</strong> below to scrub PII, verify verbatim evidence
                spans, and apply tenant escalation rules.
              </p>
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
