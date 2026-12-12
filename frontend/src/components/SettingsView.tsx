import { BellRing, CheckCircle2, KeyRound, RefreshCw, Shield } from "lucide-react";
import { FormEvent } from "react";
import {
  OperatorRole,
  TenantApiKeyRecord,
  TenantSchemaDefinitionRecord,
  TenantSchemaTemplateInfo,
  TenantUsageResponse,
} from "../api.ts";
import { formatStatusLabel, formatTimestamp } from "../formatters.ts";
import { cn } from "../lib/utils.ts";
import { Badge } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";
import { CopyButton } from "./ui/CopyButton.tsx";

interface SettingsViewProps {
  tenantId: string;
  role: OperatorRole;
  tenantUsage: TenantUsageResponse | null;
  activeSchema: TenantSchemaDefinitionRecord | null;
  availableTemplates: TenantSchemaTemplateInfo[];
  onActivateTemplate: (templateKey: string) => void;
  cfgDisplayName: string;
  cfgConfidence: string;
  cfgThresholdInr: string;
  cfgProvider: "heuristic" | "ollama" | "openai";
  cfgSinkType: "webhook" | "postgres_upsert" | "mock";
  cfgWebhookUrl: string;
  cfgTargetDsn: string;
  cfgTargetTable: string;
  cfgSlackUrl: string;
  cfgMonthlyQuota: string;
  cfgSigningSecret: string;
  revealedSigningSecret: string | null;
  onCfgDisplayNameChange: (val: string) => void;
  onCfgConfidenceChange: (val: string) => void;
  onCfgThresholdInrChange: (val: string) => void;
  onCfgProviderChange: (val: "heuristic" | "ollama" | "openai") => void;
  onCfgSinkTypeChange: (val: "webhook" | "postgres_upsert" | "mock") => void;
  onCfgWebhookUrlChange: (val: string) => void;
  onCfgTargetDsnChange: (val: string) => void;
  onCfgTargetTableChange: (val: string) => void;
  onCfgSlackUrlChange: (val: string) => void;
  onCfgMonthlyQuotaChange: (val: string) => void;
  onSaveConfig: (e: FormEvent) => void;
  onRotateSecret: () => void;
  onSendTestAlert: () => void;
  apiKeys: TenantApiKeyRecord[];
  newKeyLabel: string;
  newKeyRole: OperatorRole;
  revealedRawKey: string | null;
  onNewKeyLabelChange: (val: string) => void;
  onNewKeyRoleChange: (val: OperatorRole) => void;
  onCreateApiKey: (e: FormEvent) => void;
  onRevokeApiKey: (keyId: number) => void;
}

export function SettingsView({
  tenantId,
  role,
  tenantUsage,
  activeSchema,
  availableTemplates,
  onActivateTemplate,
  cfgDisplayName,
  cfgConfidence,
  cfgThresholdInr,
  cfgProvider,
  cfgSinkType,
  cfgWebhookUrl,
  cfgTargetDsn,
  cfgTargetTable,
  cfgSlackUrl,
  cfgMonthlyQuota,
  cfgSigningSecret,
  revealedSigningSecret,
  onCfgDisplayNameChange,
  onCfgConfidenceChange,
  onCfgThresholdInrChange,
  onCfgProviderChange,
  onCfgSinkTypeChange,
  onCfgWebhookUrlChange,
  onCfgTargetDsnChange,
  onCfgTargetTableChange,
  onCfgSlackUrlChange,
  onCfgMonthlyQuotaChange,
  onSaveConfig,
  onRotateSecret,
  onSendTestAlert,
  apiKeys,
  newKeyLabel,
  newKeyRole,
  revealedRawKey,
  onNewKeyLabelChange,
  onNewKeyRoleChange,
  onCreateApiKey,
  onRevokeApiKey,
}: SettingsViewProps) {
  const utilization = tenantUsage?.utilization_pct ?? 0;

  return (
    <div className="space-y-6">
      {/* 1. Monthly Usage & Plan Quota */}
      <section
        aria-label="Monthly Usage & Plan Quota"
        className="grid grid-cols-1 gap-4 rounded-lg border border-zinc-200/80 bg-white p-5 md:grid-cols-3"
      >
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-zinc-900">Monthly Usage &amp; Plan Quota</h2>
            <Badge tone="indigo">{tenantUsage?.billing_month ?? "Current"}</Badge>
          </div>
          <p className="mt-1 text-xs text-zinc-500">
            Real-time metered ingestion, quarantine, AI extraction, and outbound sink dispatches.
          </p>
        </div>

        <div className="space-y-3 md:col-span-2">
          <div className="flex items-baseline justify-between text-xs">
            <span className="text-zinc-600">
              Ingested:{" "}
              <strong className="tabular-nums font-mono text-zinc-900">
                {tenantUsage?.events_ingested ?? 0} / {tenantUsage?.monthly_event_quota ?? 10000}
              </strong>{" "}
              events
            </span>
            <span className="tabular-nums font-mono font-medium text-zinc-700">
              {utilization.toFixed(1)}% utilized
            </span>
          </div>

          <div
            role="progressbar"
            aria-label="Monthly event quota usage"
            aria-valuenow={Math.min(100, Math.round(utilization))}
            aria-valuemin={0}
            aria-valuemax={100}
            className="h-2 w-full overflow-hidden rounded-full border border-zinc-200/80 bg-zinc-100"
          >
            <div
              className={cn(
                "h-full rounded-full transition-all",
                utilization >= 85 ? "bg-rose-600" : "bg-zinc-900"
              )}
              style={{ width: `${Math.min(100, utilization)}%` }}
            />
          </div>

          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-2.5">
              <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                Events Ingested
              </div>
              <div className="tabular-nums mt-0.5 font-mono text-base font-semibold text-zinc-900">
                {tenantUsage?.events_ingested ?? 0}
              </div>
            </div>
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-2.5">
              <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                Events Quarantined
              </div>
              <div className="tabular-nums mt-0.5 font-mono text-base font-semibold text-amber-600">
                {tenantUsage?.events_quarantined ?? 0}
              </div>
            </div>
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-2.5">
              <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                AI Extractions
              </div>
              <div className="tabular-nums mt-0.5 font-mono text-base font-semibold text-zinc-900">
                {tenantUsage?.ai_extractions ?? 0}
              </div>
            </div>
            <div className="rounded-md border border-zinc-200/80 bg-zinc-50/60 p-2.5">
              <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
                Sink Dispatches
              </div>
              <div className="tabular-nums mt-0.5 font-mono text-base font-semibold text-emerald-600">
                {tenantUsage?.erp_dispatches ?? 0}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 2. Vertical Schema Template Selector */}
      <section
        aria-label="Vertical Schema Template Selector"
        className="grid grid-cols-1 gap-4 rounded-lg border border-zinc-200/80 bg-white p-5 md:grid-cols-3"
      >
        <div>
          <h2 className="text-sm font-semibold text-zinc-900">Vertical Schema Template</h2>
          <p className="mt-1 text-xs text-zinc-500">
            Select the domain extraction schema active for{" "}
            <span className="font-mono text-zinc-700">{tenantId}</span>.
          </p>
          <div className="mt-2">
            <Badge tone="emerald">
              <CheckCircle2 className="h-3 w-3" />
              Active: {activeSchema?.name ?? "Warehouse Shrinkage"}
            </Badge>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 md:col-span-2">
          {availableTemplates.map((tpl) => {
            const isActive = activeSchema?.template_key === tpl.template_key;
            return (
              <div
                key={tpl.template_key}
                className={cn(
                  "flex flex-col justify-between rounded-lg border p-3.5 transition-colors",
                  isActive
                    ? "border-zinc-900 bg-zinc-50/90"
                    : "border-zinc-200/80 bg-white hover:border-zinc-300"
                )}
              >
                <div>
                  <div className="text-[13px] font-semibold text-zinc-900">{tpl.name}</div>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-500">{tpl.description}</p>
                </div>
                <div className="mt-3">
                  <Button
                    variant={isActive ? "secondary" : "primary"}
                    size="sm"
                    className="w-full"
                    disabled={isActive || role === "field_tech"}
                    onClick={() => onActivateTemplate(tpl.template_key)}
                  >
                    {isActive ? "Active Template" : `Activate ${tpl.name}`}
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. Workspace Policy, Outbound Sinks & Slack Alerts */}
      <section className="grid grid-cols-1 gap-4 rounded-lg border border-zinc-200/80 bg-white p-5 md:grid-cols-3">
        <div>
          <h2 className="text-sm font-semibold text-zinc-900">
            Workspace Policy, Outbound Sinks &amp; Slack Alerts
          </h2>
          <p className="mt-1 text-xs text-zinc-500">
            Configure HITL cutoffs, BYOM LLM provider, HMAC-signed ERP webhooks or Postgres upsert
            targets, and Slack escalation alerts.
          </p>
        </div>

        <div className="md:col-span-2">
          {role === "field_tech" ? (
            <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs text-zinc-600">
              Ops Manager or Admin role is required to view or modify tenant extraction and sink
              rules.
            </div>
          ) : (
            <form className="space-y-4" onSubmit={onSaveConfig}>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Workspace Display Name</span>
                  <input
                    aria-label="Workspace Display Name"
                    value={cfgDisplayName}
                    onChange={(e) => onCfgDisplayNameChange(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Auto-Approve Confidence Cutoff (0.0 – 1.0)</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    aria-label="Auto-Approve Confidence Cutoff"
                    value={cfgConfidence}
                    onChange={(e) => onCfgConfidenceChange(e.target.value)}
                    className="tabular-nums h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Financial Escalation Threshold (INR)</span>
                  <input
                    type="number"
                    min="0"
                    aria-label="Financial Escalation Threshold (INR)"
                    value={cfgThresholdInr}
                    onChange={(e) => onCfgThresholdInrChange(e.target.value)}
                    className="tabular-nums h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>LLM Provider</span>
                  <select
                    aria-label="LLM Provider"
                    value={cfgProvider}
                    onChange={(e) =>
                      onCfgProviderChange(e.target.value as "heuristic" | "ollama" | "openai")
                    }
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  >
                    <option value="heuristic">Offline Heuristic (Zero Cost)</option>
                    <option value="ollama">Ollama (Self-Hosted Local LLM)</option>
                    <option value="openai">OpenAI-Compatible API</option>
                  </select>
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Outbound ERP Sink Type</span>
                  <select
                    aria-label="Outbound ERP Sink Type"
                    value={cfgSinkType}
                    onChange={(e) =>
                      onCfgSinkTypeChange(
                        e.target.value as "webhook" | "postgres_upsert" | "mock"
                      )
                    }
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  >
                    <option value="webhook">HMAC-Signed Webhook</option>
                    <option value="postgres_upsert">Postgres Upsert Sink</option>
                    <option value="mock">Local Mock ERP Adapter</option>
                  </select>
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Tenant ERP Webhook URL</span>
                  <input
                    type="url"
                    placeholder="https://erp.internal.corp/work-orders"
                    aria-label="Tenant ERP Webhook URL"
                    value={cfgWebhookUrl}
                    onChange={(e) => onCfgWebhookUrlChange(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Target Postgres DSN (for Postgres Upsert)</span>
                  <input
                    type="text"
                    placeholder="postgresql+psycopg://user:pass@db.corp:5432/erp"
                    aria-label="Target Postgres DSN"
                    value={cfgTargetDsn}
                    onChange={(e) => onCfgTargetDsnChange(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900"
                  />
                  <span className="block text-[11px] font-normal text-zinc-400">
                    Passwords are masked on read; re-enter full DSN with credentials to modify.
                  </span>
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Target Upsert Table Name</span>
                  <input
                    type="text"
                    aria-label="Target Upsert Table Name"
                    value={cfgTargetTable}
                    onChange={(e) => onCfgTargetTableChange(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Slack / Teams HITL Alert Webhook URL</span>
                  <input
                    type="url"
                    placeholder="https://hooks.slack.com/services/..."
                    aria-label="Slack HITL Alert Webhook URL"
                    value={cfgSlackUrl}
                    onChange={(e) => onCfgSlackUrlChange(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-xs text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>

                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Monthly Event Quota</span>
                  <input
                    type="number"
                    min="100"
                    aria-label="Monthly Event Quota"
                    value={cfgMonthlyQuota}
                    onChange={(e) => onCfgMonthlyQuotaChange(e.target.value)}
                    className="tabular-nums h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>
              </div>

              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-zinc-200/80 bg-zinc-50/70 px-3 py-2 text-xs">
                  <div className="flex min-w-0 items-center gap-2">
                    <Shield className="h-3.5 w-3.5 shrink-0 text-zinc-500" strokeWidth={1.5} />
                    <span className="font-medium text-zinc-700">
                      HMAC-SHA256 Secret (X-FieldOps-Signature):
                    </span>
                    <span className="truncate font-mono text-zinc-900">
                      {cfgSigningSecret || "Provisioned on first save"}
                    </span>
                  </div>
                  <Button variant="secondary" size="sm" onClick={onRotateSecret}>
                    <RefreshCw className="h-3 w-3" strokeWidth={1.5} />
                    <span>Rotate Secret</span>
                  </Button>
                </div>

                {revealedSigningSecret && (
                  <div className="flex items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                    <div className="min-w-0 truncate">
                      <strong>New Signing Secret (copy once):</strong>{" "}
                      <span className="font-mono">{revealedSigningSecret}</span>
                    </div>
                    <CopyButton value={revealedSigningSecret} label="Copy signing secret" />
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button type="submit" variant="primary" size="md">
                  Save Workspace Policy
                </Button>
                <Button type="button" variant="secondary" size="md" onClick={onSendTestAlert}>
                  <BellRing className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.5} />
                  <span>Send Test Alert</span>
                </Button>
              </div>
            </form>
          )}
        </div>
      </section>

      {/* 4. Scoped Ingestion & ERP API Keys */}
      <section className="grid grid-cols-1 gap-4 rounded-lg border border-zinc-200/80 bg-white p-5 md:grid-cols-3">
        <div>
          <div className="flex items-center gap-1.5">
            <KeyRound className="h-4 w-4 text-zinc-500" strokeWidth={1.5} />
            <h2 className="text-sm font-semibold text-zinc-900">
              Scoped Ingestion &amp; ERP API Keys
            </h2>
          </div>
          <p className="mt-1 text-xs text-zinc-500">
            Machine-to-machine <span className="font-mono">X-API-Key</span> credentials hashed with
            SHA-256 at rest.
          </p>
        </div>

        <div className="space-y-4 md:col-span-2">
          {role !== "admin" ? (
            <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs text-zinc-600">
              Admin role required to mint or revoke machine-to-machine{" "}
              <span className="font-mono">X-API-Key</span> credentials.
            </div>
          ) : (
            <>
              <form className="flex flex-wrap items-center gap-2" onSubmit={onCreateApiKey}>
                <input
                  placeholder="Key label (e.g. Zebra Scanner Fleet)"
                  aria-label="New API key label"
                  value={newKeyLabel}
                  onChange={(e) => onNewKeyLabelChange(e.target.value)}
                  className="h-8 flex-1 min-w-[200px] rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                />
                <select
                  aria-label="New API key role"
                  value={newKeyRole}
                  onChange={(e) => onNewKeyRoleChange(e.target.value as OperatorRole)}
                  className="h-8 rounded-md border border-zinc-200/90 bg-white px-2.5 text-xs text-zinc-800 outline-none focus:border-zinc-900"
                >
                  <option value="field_tech">Field Technician</option>
                  <option value="ops_manager">Ops Manager</option>
                  <option value="admin">Admin</option>
                </select>
                <Button type="submit" variant="primary" size="md">
                  Generate API Key
                </Button>
              </form>

              {revealedRawKey && (
                <div className="flex items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                  <div className="min-w-0 truncate">
                    <strong>New API Key (copy once):</strong>{" "}
                    <span className="font-mono">{revealedRawKey}</span>
                  </div>
                  <CopyButton value={revealedRawKey} label="Copy new API key" />
                </div>
              )}

              <div className="overflow-x-auto rounded-md border border-zinc-200/80">
                <table className="w-full border-collapse text-left text-[13px]">
                  <thead>
                    <tr className="border-b border-zinc-200/80 bg-zinc-50/70 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                      <th className="h-8 px-3">Label</th>
                      <th className="h-8 px-3">Prefix</th>
                      <th className="h-8 px-3">Role</th>
                      <th className="h-8 px-3">Status</th>
                      <th className="h-8 px-3">Created</th>
                      <th className="h-8 px-3">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200/70">
                    {apiKeys.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-6 text-center text-xs text-zinc-500">
                          No API keys provisioned for tenant <strong>{tenantId}</strong>.
                        </td>
                      </tr>
                    ) : (
                      apiKeys.map((k) => (
                        <tr key={k.id} className="hover:bg-zinc-50/80">
                          <td className="px-3 py-2 font-medium text-zinc-900">{k.label}</td>
                          <td className="px-3 py-2 font-mono text-xs text-zinc-600">
                            <span className="inline-flex items-center gap-1">
                              {k.key_prefix}…
                              <CopyButton value={k.key_prefix} label="Copy key prefix" />
                            </span>
                          </td>
                          <td className="px-3 py-2 text-xs text-zinc-700">
                            {formatStatusLabel(k.role)}
                          </td>
                          <td className="px-3 py-2">
                            <Badge tone={k.is_active ? "emerald" : "rose"}>
                              {k.is_active ? "Active" : "Revoked"}
                            </Badge>
                          </td>
                          <td className="tabular-nums px-3 py-2 font-mono text-xs text-zinc-500">
                            {formatTimestamp(k.created_at)}
                          </td>
                          <td className="px-3 py-2">
                            {k.is_active && (
                              <Button
                                variant="danger"
                                size="sm"
                                onClick={() => onRevokeApiKey(k.id)}
                              >
                                Revoke
                              </Button>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
