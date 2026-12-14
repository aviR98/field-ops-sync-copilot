import { Check, ShieldAlert, XCircle } from "lucide-react";
import { ExtractedInsightRecord, OperatorRole } from "../api.ts";
import { formatInr, formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { renderHighlightedEvidence } from "./evidenceHighlight.tsx";
import { Badge, statusToTone } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { CopyButton } from "./ui/CopyButton.tsx";

interface ReviewQueueViewProps {
  tenantId: string;
  role: OperatorRole;
  items: ExtractedInsightRecord[];
  confidenceCutoff?: number;
  financialThresholdInr?: number;
  onDecision: (insightId: number, decision: "approved" | "rejected") => void;
}

export function ReviewQueueView({
  tenantId,
  role,
  items,
  confidenceCutoff = 0.85,
  financialThresholdInr = 50000,
  onDecision,
}: ReviewQueueViewProps) {
  return (
    <section className="rounded-lg border border-zinc-200/80 bg-white">
      <div className="border-b border-zinc-200/80 px-4 py-3">
        <h2 className="text-[13px] font-semibold text-zinc-900">
          Human-in-the-Loop (HITL) Review Queue{" "}
          <span className="tabular-nums font-mono text-xs font-normal text-zinc-500">
            ({items.length})
          </span>
        </h2>
        <p className="text-xs text-zinc-500">
          Escalations held below confidence cutoff or above financial impact threshold before ERP
          outbox dispatch.
        </p>
      </div>

      <div className="p-4">
        {items.length === 0 ? (
          <div className="rounded-md border border-dashed border-zinc-200 py-10 text-center text-xs text-zinc-500">
            No insights awaiting review for tenant <strong>{tenantId}</strong>.
          </div>
        ) : (
          <div className="space-y-3">
            {items.map((insight) => {
              const impact = insight.structured_data.estimated_financial_impact_inr;
              const lowConf = insight.confidence_score < confidenceCutoff;
              const highImpact =
                typeof impact === "number" && impact > financialThresholdInr;
              const pauseReason = highImpact
                ? `Impact > ${formatInr(financialThresholdInr)} threshold`
                : lowConf
                  ? `Confidence < ${Math.round(confidenceCutoff * 100)}% cutoff`
                  : "Policy Review Required";

              return (
                <article
                  key={insight.id}
                  className="rounded-lg border border-zinc-200/90 bg-zinc-50/40 p-4 transition-colors hover:bg-white"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-zinc-900">
                        Insight #{insight.id}
                      </span>
                      <span className="font-mono text-xs text-zinc-400">
                        (Event #{insight.event_id})
                      </span>
                      <Badge tone={statusToTone(insight.structured_data.urgency)}>
                        {formatStatusLabel(insight.structured_data.urgency)}
                      </Badge>
                      <Badge tone="amber" className="tabular-nums font-mono">
                        Confidence: {(insight.confidence_score * 100).toFixed(0)}%
                      </Badge>
                      <Badge tone="neutral">
                        <ShieldAlert className="h-3 w-3 text-amber-600" strokeWidth={1.75} />
                        {pauseReason}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone="neutral">
                        {formatStatusLabel(insight.structured_data.incident_category)}
                      </Badge>
                      <span className="tabular-nums font-mono text-[11px] text-zinc-400">
                        {formatTimestamp(insight.created_at)}
                      </span>
                    </div>
                  </div>

                  <p className="mt-3 rounded-md border border-zinc-200/80 bg-white p-3 text-[13px] leading-relaxed text-zinc-800">
                    {renderHighlightedEvidence(
                      insight.redacted_notes,
                      insight.structured_data.evidence_spans ?? []
                    )}
                  </p>

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-600">
                      <span className="inline-flex items-center gap-1">
                        <span>SKUs:</span>
                        {insight.structured_data.sku_codes?.length ? (
                          insight.structured_data.sku_codes.map((sku) => (
                            <span
                              key={sku}
                              className="inline-flex items-center gap-0.5 rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[11px] text-zinc-800"
                              translate="no"
                            >
                              {sku}
                              <CopyButton value={sku} label={`Copy ${sku}`} className="h-4 w-4" />
                            </span>
                          ))
                        ) : (
                          <span className="font-mono">None</span>
                        )}
                      </span>
                      <span>
                        Est. Impact:{" "}
                        <strong className="tabular-nums font-mono text-zinc-900">
                          {formatInr(impact)}
                        </strong>
                      </span>
                      <span>
                        PII Scrubbed:{" "}
                        <span className="tabular-nums font-mono text-zinc-900">
                          {insight.pii_redacted_count}
                        </span>
                      </span>
                    </div>

                    {role !== "field_tech" ? (
                      <div className="flex items-center gap-2">
                        <Button
                          variant="success"
                          size="sm"
                          onClick={() => onDecision(insight.id, "approved")}
                        >
                          <Check className="h-3.5 w-3.5" strokeWidth={1.75} />
                          <span>Approve &amp; Queue ERP Sync</span>
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          onClick={() => onDecision(insight.id, "rejected")}
                        >
                          <XCircle className="h-3.5 w-3.5" strokeWidth={1.5} />
                          <span>Reject</span>
                        </Button>
                      </div>
                    ) : (
                      <Badge tone="neutral">Read-Only (Manager Approval Required)</Badge>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
