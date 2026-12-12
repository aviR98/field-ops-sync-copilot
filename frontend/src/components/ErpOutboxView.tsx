import { Send } from "lucide-react";
import { useMemo } from "react";
import { ErpSyncJobRecord } from "../api.ts";
import { formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { Badge, statusToTone } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { CopyButton } from "./ui/CopyButton.tsx";
import { DataTable, DataTableColumnDef } from "./ui/DataTable.tsx";

interface ErpOutboxViewProps {
  tenantId: string;
  jobs: ErpSyncJobRecord[];
  isSyncing: boolean;
  onDispatchErp: () => void;
}

export function ErpOutboxView({
  tenantId,
  jobs,
  isSyncing,
  onDispatchErp,
}: ErpOutboxViewProps) {
  const columns = useMemo<DataTableColumnDef<ErpSyncJobRecord>[]>(
    () => [
      {
        accessorKey: "id",
        header: "Job",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500">#{row.original.id}</span>
        ),
      },
      {
        accessorKey: "event_id",
        header: "Event",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-800">
            Event #{row.original.event_id}
          </span>
        ),
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => (
          <Badge tone={statusToTone(row.original.status)}>
            {formatStatusLabel(row.original.status)}
          </Badge>
        ),
      },
      {
        accessorKey: "attempt_count",
        header: "Attempts",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-700">
            {row.original.attempt_count}/{row.original.max_attempts}
          </span>
        ),
      },
      {
        accessorKey: "external_erp_ref",
        header: "External ERP Ref",
        cell: ({ row }) =>
          row.original.external_erp_ref ? (
            <div className="flex items-center gap-1" translate="no">
              <span className="font-mono text-xs text-zinc-900">
                {row.original.external_erp_ref}
              </span>
              <CopyButton value={row.original.external_erp_ref} label="Copy ERP ref" />
            </div>
          ) : (
            <span className="font-mono text-xs text-zinc-400">—</span>
          ),
      },
      {
        accessorKey: "synced_at",
        header: "Synced At",
        cell: ({ row }) => (
          <span className="tabular-nums font-mono text-xs text-zinc-500 whitespace-nowrap">
            {formatTimestamp(row.original.synced_at)}
          </span>
        ),
      },
    ],
    []
  );

  return (
    <section className="rounded-lg border border-zinc-200/80 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200/80 px-4 py-3">
        <div>
          <h2 className="text-[13px] font-semibold text-zinc-900">
            Outbound Legacy ERP Sync Outbox
          </h2>
          <p className="text-xs text-zinc-500">
            Transactional delivery queue protected by per-tenant circuit breakers and HMAC signing.
          </p>
        </div>
        <Button variant="primary" size="md" onClick={onDispatchErp}>
          <Send className="h-3.5 w-3.5" strokeWidth={1.5} />
          <span>Dispatch to Legacy ERP</span>
        </Button>
      </div>

      <DataTable
        data={jobs}
        columns={columns}
        loading={isSyncing}
        getRowId={(row) => String(row.id)}
        emptyState={
          <span>
            No ERP sync jobs enqueued yet for tenant <strong>{tenantId}</strong>.
          </span>
        }
      />
    </section>
  );
}
