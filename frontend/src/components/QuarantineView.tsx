import { Wand2 } from "lucide-react";
import { useMemo } from "react";
import { QuarantinedEventRecord } from "../api.ts";
import { formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { Badge } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { DataTable, DataTableColumnDef } from "./ui/DataTable.tsx";

interface QuarantineViewProps {
  tenantId: string;
  items: QuarantinedEventRecord[];
  isSyncing: boolean;
  selectedId: number | null;
  onSelectItem: (item: QuarantinedEventRecord) => void;
  healOldKey: string;
  healNewKey: string;
  healDefaultKey: string;
  healDefaultVal: string;
  onHealOldKeyChange: (val: string) => void;
  onHealNewKeyChange: (val: string) => void;
  onHealDefaultKeyChange: (val: string) => void;
  onHealDefaultValChange: (val: string) => void;
  isBulkHealing?: boolean;
  onBulkHeal: () => void;
}

export function QuarantineView({
  tenantId,
  items,
  isSyncing,
  selectedId,
  onSelectItem,
  healOldKey,
  healNewKey,
  healDefaultKey,
  healDefaultVal,
  onHealOldKeyChange,
  onHealNewKeyChange,
  onHealDefaultKeyChange,
  onHealDefaultValChange,
  isBulkHealing = false,
  onBulkHeal,
}: QuarantineViewProps) {
  const columns = useMemo<DataTableColumnDef<QuarantinedEventRecord>[]>(
    () => [
      {
        accessorKey: "id",
        header: "ID",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500">#{row.original.id}</span>
        ),
      },
      {
        accessorKey: "source_hint",
        header: "Source Hint",
        cell: ({ row }) => (
          <span className="font-mono text-xs text-zinc-800">
            {row.original.source_hint ?? "—"}
          </span>
        ),
      },
      {
        accessorKey: "error_reason",
        header: "Schema Error",
        cell: ({ row }) => (
          <Badge tone="rose" className="max-w-sm truncate font-mono text-[11px]">
            {row.original.error_reason}
          </Badge>
        ),
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <Badge tone="amber">{formatStatusLabel(row.original.status)}</Badge>,
      },
      {
        accessorKey: "created_at",
        header: "Captured",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500 whitespace-nowrap">
            {formatTimestamp(row.original.created_at)}
          </span>
        ),
      },
      {
        id: "actions",
        header: "Action",
        enableSorting: false,
        cell: ({ row }) => (
          <Button
            variant="secondary"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onSelectItem(row.original);
            }}
          >
            Inspect &amp; Patch
          </Button>
        ),
      },
    ],
    [onSelectItem]
  );

  return (
    <div className="space-y-4">
      <section
        aria-label="Bulk Auto-Heal Rules"
        className="rounded-lg border border-zinc-200/80 bg-white p-4"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-[13px] font-semibold text-zinc-900">Bulk Auto-Heal Rule Bar</h2>
            <p className="text-xs text-zinc-500">
              Rename drifted legacy keys and apply fallback defaults across open quarantined
              payloads for <span className="font-mono">{tenantId}</span>.
            </p>
          </div>
          <Button variant="primary" size="md" disabled={isBulkHealing} onClick={onBulkHeal}>
            <Wand2 className="h-3.5 w-3.5" strokeWidth={1.5} />
            <span>{isBulkHealing ? "Healing..." : "Run Bulk Auto-Heal"}</span>
          </Button>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block space-y-1 text-xs font-medium text-zinc-700">
            <span>Legacy Field Name</span>
            <input
              aria-label="Bulk heal rename from"
              value={healOldKey}
              onChange={(e) => onHealOldKeyChange(e.target.value)}
              className="h-8 w-full rounded-md border border-zinc-200/90 bg-zinc-50/60 px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900 focus:bg-white"
            />
          </label>
          <label className="block space-y-1 text-xs font-medium text-zinc-700">
            <span>Target Schema Field</span>
            <input
              aria-label="Bulk heal rename to"
              value={healNewKey}
              onChange={(e) => onHealNewKeyChange(e.target.value)}
              className="h-8 w-full rounded-md border border-zinc-200/90 bg-zinc-50/60 px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900 focus:bg-white"
            />
          </label>
          <label className="block space-y-1 text-xs font-medium text-zinc-700">
            <span>Default Field</span>
            <input
              aria-label="Bulk heal default key"
              value={healDefaultKey}
              onChange={(e) => onHealDefaultKeyChange(e.target.value)}
              className="h-8 w-full rounded-md border border-zinc-200/90 bg-zinc-50/60 px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900 focus:bg-white"
            />
          </label>
          <label className="block space-y-1 text-xs font-medium text-zinc-700">
            <span>Default Value</span>
            <input
              aria-label="Bulk heal default value"
              value={healDefaultVal}
              onChange={(e) => onHealDefaultValChange(e.target.value)}
              className="h-8 w-full rounded-md border border-zinc-200/90 bg-zinc-50/60 px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900 focus:bg-white"
            />
          </label>
        </div>
      </section>

      <section className="rounded-lg border border-zinc-200/80 bg-white">
        <div className="border-b border-zinc-200/80 px-4 py-3">
          <h2 className="text-[13px] font-semibold text-zinc-900">
            Dead-Letter Quarantine Queue{" "}
            <span className="tabular-nums font-mono text-xs font-normal text-zinc-500">
              ({items.length})
            </span>
          </h2>
          <p className="text-xs text-zinc-500">
            Select any quarantined payload to open the slide-over JSON Patch &amp; Replay drawer.
          </p>
        </div>

        <DataTable
          data={items}
          columns={columns}
          loading={isSyncing}
          onRowClick={onSelectItem}
          isRowSelected={(row) => row.id === selectedId}
          getRowId={(row) => String(row.id)}
          emptyState={
            <span>
              No open quarantined payloads for tenant <strong>{tenantId}</strong>.
            </span>
          }
        />
      </section>
    </div>
  );
}
