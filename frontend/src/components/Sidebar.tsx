import {
  Activity,
  AlertTriangle,
  Box,
  CheckSquare,
  HelpCircle,
  Layers,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings,
} from "lucide-react";
import { OperatorRole, TenantMetrics } from "../api.ts";
import { formatStatusLabel } from "../formatters.ts";
import { cn } from "../lib/utils.ts";
import { Badge } from "./ui/Badge.tsx";

export type ActiveTab = "telemetry" | "quarantine" | "review" | "erp" | "settings" | "help";

interface SidebarProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  tenantId: string;
  role: OperatorRole;
  operatorEmail: string;
  metrics: TenantMetrics | null;
  isSyncing: boolean;
  onTriggerQuickSearch: () => void;
  onSignOut: () => void;
}

export function Sidebar({
  activeTab,
  onSelectTab,
  collapsed,
  onToggleCollapse,
  tenantId,
  role,
  operatorEmail,
  metrics,
  isSyncing,
  onTriggerQuickSearch,
  onSignOut,
}: SidebarProps) {
  const allNavItems: Array<{
    id: ActiveTab;
    label: string;
    icon: typeof Activity;
    count?: number;
    alert?: boolean;
    roles: OperatorRole[];
  }> = [
    {
      id: "telemetry",
      label: "Live Telemetry & Search",
      icon: Activity,
      count: metrics?.processed_events_total ?? 0,
      roles: ["field_tech", "ops_manager", "admin"],
    },
    {
      id: "quarantine",
      label: "Dead-Letter Quarantine",
      icon: AlertTriangle,
      count: metrics?.quarantined_open_total ?? 0,
      alert: (metrics?.quarantined_open_total ?? 0) > 0,
      roles: ["ops_manager", "admin"],
    },
    {
      id: "review",
      label: "HITL Review Queue",
      icon: CheckSquare,
      count: metrics?.insights_needs_review_total ?? 0,
      alert: (metrics?.insights_needs_review_total ?? 0) > 0,
      roles: ["field_tech", "ops_manager", "admin"],
    },
    {
      id: "erp",
      label: "ERP Sync Outbox",
      icon: Box,
      count: metrics?.erp_pending_total ?? 0,
      roles: ["ops_manager", "admin"],
    },
    {
      id: "settings",
      label:
        role === "admin"
          ? "Workspace & API Keys"
          : role === "ops_manager"
            ? "Workspace & Policy"
            : "Workspace & Usage",
      icon: Settings,
      roles: ["field_tech", "ops_manager", "admin"],
    },
    {
      id: "help",
      label: "Help & Role Guide",
      icon: HelpCircle,
      roles: ["field_tech", "ops_manager", "admin"],
    },
  ];
  const navItems = allNavItems.filter((item) => item.roles.includes(role));

  return (
    <aside
      aria-label="Primary Navigation"
      className={cn(
        "flex shrink-0 flex-col border-b border-zinc-200/80 bg-white lg:sticky lg:top-0 lg:h-screen lg:overflow-y-auto lg:border-r lg:border-b-0 transition-all duration-150",
        collapsed ? "lg:w-16" : "lg:w-64"
      )}
    >
      <div
        className={cn(
          "flex h-14 items-center border-b border-zinc-200/80",
          collapsed ? "justify-center px-2" : "justify-between gap-2 px-3.5"
        )}
      >
        {!collapsed && (
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-zinc-900 text-white">
              <Layers className="h-4 w-4" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold leading-tight text-zinc-900">
                Field Ops Copilot
              </p>
              <p className="truncate text-[11px] text-zinc-500">ERP Sync Control Plane</p>
            </div>
          </div>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="hidden h-7 w-7 items-center justify-center rounded-md text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 lg:inline-flex cursor-pointer"
        >
          {collapsed ? (
            <PanelLeftOpen className="h-4 w-4" strokeWidth={1.5} />
          ) : (
            <PanelLeftClose className="h-4 w-4" strokeWidth={1.5} />
          )}
        </button>
      </div>

      {!collapsed && (
        <div className="border-b border-zinc-200/70 px-3.5 py-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate font-mono text-xs font-medium text-zinc-800">
              {tenantId}
            </span>
            <Badge tone={role === "admin" ? "indigo" : role === "ops_manager" ? "emerald" : "neutral"}>
              {formatStatusLabel(role)}
            </Badge>
          </div>
          <p className="mt-0.5 truncate text-[11px] text-zinc-500">{operatorEmail}</p>
        </div>
      )}

      <nav className="flex flex-1 flex-wrap gap-1 p-2.5 lg:flex-col lg:flex-nowrap">
        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              title={collapsed ? item.label : undefined}
              className={cn(
                "flex items-center justify-between gap-2 rounded-md px-2.5 py-2 text-[13px] font-medium transition-colors cursor-pointer lg:w-full",
                isActive
                  ? "bg-zinc-900 text-white"
                  : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
              )}
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <Icon className="h-4 w-4 shrink-0" strokeWidth={1.5} />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </span>
              {!collapsed && typeof item.count === "number" && (
                <span
                  className={cn(
                    "tabular-nums rounded-full px-1.5 py-0.5 font-mono text-[11px] leading-none",
                    isActive
                      ? "bg-white/15 text-white"
                      : item.alert
                        ? "bg-amber-50 text-amber-700 border border-amber-200/80"
                        : "bg-zinc-100 text-zinc-600"
                  )}
                >
                  {item.count}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="border-t border-zinc-200/80 p-3 space-y-2">
        {!collapsed && (
          <div className="flex items-center justify-between gap-2 px-1 text-[11px] text-zinc-500">
            <span className="inline-flex items-center gap-1.5" aria-live="polite">
              <span
                className={cn(
                  "h-1.5 w-1.5 rounded-full",
                  isSyncing ? "animate-pulse bg-amber-500" : "bg-emerald-500"
                )}
              />
              {isSyncing ? "Syncing…" : "JWT Active"}
            </span>
            <button
              type="button"
              onClick={onTriggerQuickSearch}
              className="inline-flex items-center gap-1 rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 font-mono text-[10px] text-zinc-500 hover:text-zinc-800 cursor-pointer"
            >
              <Search className="h-2.5 w-2.5" />
              ⌘K
            </button>
          </div>
        )}
        <button
          type="button"
          onClick={onSignOut}
          title={collapsed ? "Sign Out / Switch Workspace" : undefined}
          className="flex w-full items-center justify-center gap-2 rounded-md border border-zinc-200/90 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50 hover:text-zinc-900 cursor-pointer"
        >
          <LogOut className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />
          {!collapsed && <span>Sign Out / Switch Workspace</span>}
        </button>
      </div>
    </aside>
  );
}
