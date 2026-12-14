import { LogOut, Plus, RefreshCw, Search, Upload } from "lucide-react";
import { ChangeEvent } from "react";
import { OperatorRole } from "../api.ts";
import { cn } from "../lib/utils.ts";
import { ActiveTab } from "./Sidebar.tsx";
import { Button } from "./ui/Button.tsx";

function getTabTitle(tab: ActiveTab, role: OperatorRole): string {
  if (tab === "settings") {
    if (role === "admin") return "Workspace & API Keys";
    if (role === "ops_manager") return "Workspace & Policy";
    return "Workspace & Usage";
  }
  const titles: Record<Exclude<ActiveTab, "settings">, string> = {
    telemetry: "Live Telemetry & Search",
    quarantine: "Dead-Letter Quarantine",
    review: "HITL Review Queue",
    erp: "ERP Sync Outbox",
    help: "Help & Role Guide",
  };
  return titles[tab];
}

interface TopbarProps {
  activeTab: ActiveTab;
  tenantId: string;
  role: OperatorRole;
  isSyncing: boolean;
  onTriggerQuickSearch: () => void;
  onOpenIngest: () => void;
  onUploadBatch: (e: ChangeEvent<HTMLInputElement>) => void;
  onRefresh: () => void;
  onSignOut: () => void;
}

export function Topbar({
  activeTab,
  tenantId,
  role,
  isSyncing,
  onTriggerQuickSearch,
  onOpenIngest,
  onUploadBatch,
  onRefresh,
  onSignOut,
}: TopbarProps) {
  return (
    <header className="sticky top-0 z-20 flex min-h-14 flex-wrap items-center justify-between gap-3 border-b border-zinc-200/80 bg-white/95 px-5 py-2 backdrop-blur-xs">
      <div className="min-w-0">
        <div className="flex items-center gap-2 text-[11px] font-medium text-zinc-400">
          <span className="font-mono text-zinc-500">{tenantId}</span>
          <span>/</span>
          <span className="text-zinc-600">{getTabTitle(activeTab, role)}</span>
        </div>
        <h1 className="truncate text-sm font-semibold tracking-tight text-zinc-900">
          Field Ops &amp; Legacy ERP Sync Copilot
        </h1>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onTriggerQuickSearch}
          className="hidden h-8 items-center gap-2 rounded-md border border-zinc-200/90 bg-zinc-50/80 px-2.5 text-xs text-zinc-500 transition-colors hover:border-zinc-300 hover:bg-white hover:text-zinc-800 sm:inline-flex cursor-pointer"
        >
          <Search className="h-3.5 w-3.5" strokeWidth={1.5} />
          <span>Hybrid search…</span>
          <kbd className="rounded border border-zinc-200 bg-white px-1 py-0.5 font-mono text-[10px] text-zinc-500">
            ⌘K
          </kbd>
        </button>

        <Button variant="primary" size="md" onClick={onOpenIngest}>
          <Plus className="h-3.5 w-3.5" strokeWidth={1.75} />
          <span>+ Ingest Event</span>
        </Button>

        {role !== "field_tech" && (
          <label className="relative inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-zinc-200/90 bg-white px-3 text-[13px] font-medium text-zinc-800 shadow-xs transition-colors hover:bg-zinc-50 hover:border-zinc-300">
            <Upload className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.5} />
            <span>Upload CSV / JSONL</span>
            <input
              type="file"
              accept=".csv,.jsonl,.json,.txt"
              className="sr-only"
              aria-label="Upload CSV or JSONL batch"
              onChange={onUploadBatch}
            />
          </label>
        )}

        <Button variant="secondary" size="md" onClick={onRefresh}>
          <RefreshCw
            className={cn("h-3.5 w-3.5 text-zinc-500", isSyncing && "animate-spin")}
            strokeWidth={1.5}
          />
          <span>Refresh</span>
        </Button>

        <Button variant="ghost" size="md" onClick={onSignOut} aria-label="Logout">
          <LogOut className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.5} />
          <span>Logout</span>
        </Button>
      </div>
    </header>
  );
}
