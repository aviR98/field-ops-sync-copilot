import { Search, ShieldCheck, Sparkles, X } from "lucide-react";
import { FormEvent, RefObject, useMemo } from "react";
import {
  ExtractedInsightRecord,
  HybridSearchHit,
  OperatorRole,
  ProcessedEventRecord,
  TenantMetrics,
} from "../api.ts";
import { formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { ActiveTab } from "./Sidebar.tsx";
import { Badge, statusToTone } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { CopyButton } from "./ui/CopyButton.tsx";
import { DataTable, DataTableColumnDef } from "./ui/DataTable.tsx";

interface TelemetryViewProps {
  role: OperatorRole;
  metrics: TenantMetrics | null;
  events: ProcessedEventRecord[];
  filteredEvents: ProcessedEventRecord[];
  insightByEventId: Map<number, ExtractedInsightRecord>;
  uniqueSites: string[];
  siteFilter: string;
  statusFilter: string;
  onSiteFilterChange: (val: string) => void;
  onStatusFilterChange: (val: string) => void;
  searchQuery: string;
  onSearchQueryChange: (val: string) => void;
  onSubmitSearch: (e: FormEvent) => void;
  onClearSearch: () => void;
  searchHits: HybridSearchHit[] | null;
  searchInputRef: RefObject<HTMLInputElement | null>;
  isSyncing: boolean;
  extractingEventId: number | null;
  selectedEventId: number | null;
  onSelectEvent: (event: ProcessedEventRecord) => void;
  onExtractEvent: (eventId: number) => void;
  quickstartDismissed: boolean;
  onDismissQuickstart: () => void;
  onSwitchTab: (tab: ActiveTab) => void;
  onOpenIngestHitl: () => void;
}

export function TelemetryView({
  role,
  metrics,
  events,
  filteredEvents,
  insightByEventId,
  uniqueSites,
  siteFilter,
  statusFilter,
  onSiteFilterChange,
  onStatusFilterChange,
  searchQuery,
  onSearchQueryChange,
  onSubmitSearch,
  onClearSearch,
  searchHits,
  searchInputRef,
  isSyncing,
  extractingEventId,
  selectedEventId,
  onSelectEvent,
  onExtractEvent,
  quickstartDismissed,
  onDismissQuickstart,
  onSwitchTab,
  onOpenIngestHitl,
}: TelemetryViewProps) {
  const columns = useMemo<DataTableColumnDef<ProcessedEventRecord>[]>(
    () => [
      {
        accessorKey: "id",
        header: "ID",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500">#{row.original.id}</span>
        ),
      },
      {
        accessorKey: "idempotency_key",
        header: "Idempotency Key",
        cell: ({ row }) => (
          <div className="flex items-center gap-1">
            <span
              className="max-w-[140px] truncate font-mono text-xs text-zinc-700"
              title={row.original.idempotency_key}
            >
              {row.original.idempotency_key}
            </span>
            <CopyButton value={row.original.idempotency_key} label="Copy key" />
          </div>
        ),
      },
      {
        accessorKey: "site_code",
        header: "Site",
        cell: ({ row }) => (
          <span className="font-mono text-xs font-medium text-zinc-900" translate="no">
            {row.original.site_code}
          </span>
        ),
      },
      {
        accessorKey: "ingested_at",
        header: "Captured",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500 whitespace-nowrap">
            {formatTimestamp(row.original.ingested_at)}
          </span>
        ),
      },
      {
        accessorKey: "raw_notes",
        header: "Notes",
        cell: ({ row }) => {
          const ins = insightByEventId.get(row.original.id);
          const preview = ins?.redacted_notes ?? row.original.raw_notes;
          return (
            <span className="block max-w-xs truncate text-[13px] text-zinc-700" title={preview}>
              {preview}
            </span>
          );
        },
      },
      {
        id: "status",
        header: "Status",
        accessorFn: (row) => insightByEventId.get(row.id)?.review_status ?? "not_extracted",
        cell: ({ row }) => {
          const ins = insightByEventId.get(row.original.id);
          const rawStatus = ins?.review_status ?? "not_extracted";
          return (
            <Badge tone={ins ? statusToTone(rawStatus) : "neutral"}>
              {formatStatusLabel(rawStatus)}
            </Badge>
          );
        },
      },
      {
        id: "actions",
        header: "Action",
        enableSorting: false,
        cell: ({ row }) => {
          const ev = row.original;
          const ins = insightByEventId.get(ev.id);
          const isBusy = extractingEventId === ev.id;
          return ins ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={(e) => {
                e.stopPropagation();
                onSelectEvent(ev);
              }}
            >
              View Insight
            </Button>
          ) : (
            <Button
              variant="primary"
              size="sm"
              disabled={isBusy}
              onClick={(e) => {
                e.stopPropagation();
                onExtractEvent(ev.id);
              }}
            >
              <Sparkles className="h-3 w-3" strokeWidth={1.75} />
              <span>{isBusy ? "Extracting…" : "Extract Insight"}</span>
            </Button>
          );
        },
      },
    ],
    [insightByEventId, extractingEventId, onSelectEvent, onExtractEvent]
  );

  return (
    <div className="space-y-5">
      {!quickstartDismissed && events.length === 0 && (
        <section
          aria-label="3-Step Workspace Quickstart"
          className="rounded-lg border border-zinc-200/90 bg-white p-4"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-zinc-900">
                Workspace Onboarding Quickstart
              </h2>
              <p className="text-xs text-zinc-500">
                Configure your vertical contract, ingest field telemetry, and verify delivery.
              </p>
            </div>
            <Button variant="ghost" size="sm" onClick={onDismissQuickstart}>
              <X className="h-3.5 w-3.5" />
              <span>Dismiss</span>
            </Button>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-3">
              <div className="text-xs font-semibold text-zinc-900">1. Pick Vertical Template</div>
              <p className="mt-1 text-xs text-zinc-500">
                Choose Warehouse Shrinkage, Field Maintenance, or Logistics POD Exception.
              </p>
              <Button
                variant="secondary"
                size="sm"
                className="mt-2.5"
                onClick={() => onSwitchTab("settings")}
              >
                Open Templates
              </Button>
            </div>
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-3">
              <div className="text-xs font-semibold text-zinc-900">
                2. Upload CSV or Ingest Event
              </div>
              <p className="mt-1 text-xs text-zinc-500">
                Drop legacy exports or trigger a live field audit with PII + SKU cues.
              </p>
              <Button
                variant="secondary"
                size="sm"
                className="mt-2.5"
                onClick={onOpenIngestHitl}
              >
                Try Sample Event
              </Button>
            </div>
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-3">
              <div className="text-xs font-semibold text-zinc-900">
                3. Review HITL &amp; Sync to Sink
              </div>
              <p className="mt-1 text-xs text-zinc-500">
                Approve escalations and flush verified orders to Webhook or Postgres.
              </p>
              {role !== "field_tech" ? (
                <Button
                  variant="secondary"
                  size="sm"
                  className="mt-2.5"
                  onClick={() => onSwitchTab("erp")}
                >
                  View ERP Outbox
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  size="sm"
                  className="mt-2.5"
                  onClick={() => onSwitchTab("review")}
                >
                  View HITL Queue
                </Button>
              )}
            </div>
          </div>
        </section>
      )}

      {/* 4-column compact KPI strip */}
      <section aria-label="Tenant KPI Summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-lg border border-zinc-200/80 bg-white p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Processed Events
          </div>
          <div className="tabular-nums mt-1.5 font-mono text-2xl font-semibold tracking-tight text-zinc-900">
            {metrics?.processed_events_total ?? 0}
          </div>
          <div className="mt-1 inline-flex items-center gap-1 text-[11px] text-zinc-500">
            <ShieldCheck className="h-3 w-3 text-emerald-600" strokeWidth={1.75} />
            <span>
              <span className="tabular-nums font-mono">{metrics?.total_pii_redacted ?? 0}</span> PII
              scrubbed
            </span>
          </div>
        </div>

        <div className="rounded-lg border border-zinc-200/80 bg-white p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Open Quarantine
          </div>
          <div className="tabular-nums mt-1.5 font-mono text-2xl font-semibold tracking-tight text-amber-600">
            {metrics?.quarantined_open_total ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            <span className="tabular-nums font-mono">
              {metrics?.quarantined_replayed_total ?? 0}
            </span>{" "}
            replayed cleanly
          </div>
        </div>

        <div className="rounded-lg border border-zinc-200/80 bg-white p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Needs HITL Review
          </div>
          <div className="tabular-nums mt-1.5 font-mono text-2xl font-semibold tracking-tight text-amber-600">
            {metrics?.insights_needs_review_total ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            <span className="tabular-nums font-mono">
              {metrics?.insights_auto_approved_total ?? 0}
            </span>{" "}
            auto-approved
          </div>
        </div>

        <div className="rounded-lg border border-zinc-200/80 bg-white p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            ERP Synced
          </div>
          <div className="tabular-nums mt-1.5 font-mono text-2xl font-semibold tracking-tight text-emerald-600">
            {metrics?.erp_synced_total ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            <span className="tabular-nums font-mono">{metrics?.erp_pending_total ?? 0}</span>{" "}
            queued in outbox
          </div>
        </div>
      </section>

      {/* Hybrid Search */}
      <section className="rounded-lg border border-zinc-200/80 bg-white p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-[13px] font-semibold text-zinc-900">
              Hybrid Search (BM25 Lexical + Semantic RRF)
            </h2>
            <p className="text-xs text-zinc-500">
              Tenant-isolated exact SKU matching fused with semantic cosine ranking.
            </p>
          </div>
          <Badge tone="neutral">k=60 RRF</Badge>
        </div>

        <form className="flex flex-wrap items-center gap-2" onSubmit={onSubmitSearch}>
          <div className="relative flex-1 min-w-[220px]">
            <Search
              className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-400"
              strokeWidth={1.5}
            />
            <input
              ref={searchInputRef}
              name="search_query"
              aria-label="Search events"
              placeholder="Search SKU-90210, BLR-WH-01, or 'refrigeration malfunction'…"
              value={searchQuery}
              onChange={(e) => onSearchQueryChange(e.target.value)}
              className="h-8 w-full rounded-md border border-zinc-200/90 bg-zinc-50/70 pl-8 pr-3 text-[13px] text-zinc-900 outline-none transition-colors focus:border-zinc-900 focus:bg-white"
            />
          </div>
          <Button type="submit" variant="primary" size="md">
            Search
          </Button>
          {searchHits !== null && (
            <Button type="button" variant="secondary" size="md" onClick={onClearSearch}>
              Clear
            </Button>
          )}
        </form>

        {searchHits !== null && (
          <div className="mt-3 overflow-x-auto rounded-md border border-zinc-200/80">
            <table className="w-full border-collapse text-left text-[13px]">
              <thead>
                <tr className="border-b border-zinc-200/80 bg-zinc-50/70 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  <th className="h-8 px-3">Event</th>
                  <th className="h-8 px-3">Site</th>
                  <th className="h-8 px-3">Lex / Sem / RRF</th>
                  <th className="h-8 px-3">Redacted Snippet</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200/70">
                {searchHits.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-3 py-4 text-center text-xs text-zinc-500">
                      No matching events found for this tenant.
                    </td>
                  </tr>
                ) : (
                  searchHits.map((hit) => (
                    <tr key={hit.event_id} className="hover:bg-zinc-50/80">
                      <td className="tabular-nums px-3 py-2 font-mono text-xs text-zinc-500">
                        #{hit.event_id}
                      </td>
                      <td className="px-3 py-2 font-mono text-xs font-medium" translate="no">
                        {hit.site_code}
                      </td>
                      <td className="tabular-nums px-3 py-2 font-mono text-xs text-zinc-600">
                        {hit.lexical_score.toFixed(2)} / {hit.semantic_score.toFixed(2)} /{" "}
                        <strong className="text-zinc-900">{hit.rrf_score.toFixed(4)}</strong>
                      </td>
                      <td className="px-3 py-2 text-[13px] text-zinc-800">
                        {hit.redacted_snippet}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Sortable DataTable of Processed Events */}
      <section className="rounded-lg border border-zinc-200/80 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200/80 px-4 py-3">
          <div>
            <h2 className="text-[13px] font-semibold text-zinc-900">
              Recent Processed Events{" "}
              <span className="tabular-nums font-mono text-xs font-normal text-zinc-500">
                ({filteredEvents.length})
              </span>
            </h2>
            <p className="text-xs text-zinc-500">
              Click any row to inspect PII-redacted evidence spans and extracted work orders.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter by site"
              value={siteFilter}
              onChange={(e) => onSiteFilterChange(e.target.value)}
              className="h-8 rounded-md border border-zinc-200/90 bg-white px-2.5 text-xs text-zinc-700 outline-none focus:border-zinc-900"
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
              onChange={(e) => onStatusFilterChange(e.target.value)}
              className="h-8 rounded-md border border-zinc-200/90 bg-white px-2.5 text-xs text-zinc-700 outline-none focus:border-zinc-900"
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

        <DataTable
          data={filteredEvents}
          columns={columns}
          loading={isSyncing}
          onRowClick={onSelectEvent}
          isRowSelected={(row) => row.id === selectedEventId}
          getRowId={(row) => String(row.id)}
          emptyState={
            <span>
              No events match the active filters. Click <strong>+ Ingest Event</strong> to add one.
            </span>
          }
        />
      </section>
    </div>
  );
}
