import {
  Activity,
  AlertTriangle,
  BookOpen,
  Box,
  CheckCircle2,
  CheckSquare,
  KeyRound,
  Lock,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from "lucide-react";
import { OperatorRole } from "../api.ts";
import { cn } from "../lib/utils.ts";
import { ActiveTab } from "./Sidebar.tsx";
import { Badge } from "./ui/Badge.tsx";
import { Button } from "./ui/Button.tsx";

interface HelpViewProps {
  tenantId: string;
  role: OperatorRole;
  operatorEmail: string;
  onNavigateTab: (tab: ActiveTab) => void;
}

interface RoleProfile {
  label: string;
  tone: "emerald" | "indigo" | "neutral";
  summary: string;
  canDo: string[];
  cannotDo: string[];
}

const ROLE_PROFILES: Record<OperatorRole, RoleProfile> = {
  field_tech: {
    label: "Field Tech (Read & Edge Ingest)",
    tone: "neutral",
    summary:
      "Frontline scanner, warehouse device, and technician role. Built to submit single events, search incidents, and trigger initial PII-safe AI extraction without modifying rules or approving payouts.",
    canDo: [
      "Send single audit events via POST /ingest (+ Ingest Event modal)",
      "Browse Processed Events, tenant KPIs, and Hybrid Search (BM25 + Semantic RRF)",
      "Run initial AI extraction on an unextracted event (POST /events/{id}/extract)",
      "View the HITL Review Queue, active vertical schema definition, and monthly usage meter",
    ],
    cannotDo: [
      "Upload CSV/JSONL batch files or export full redacted datasets (GET /events/export)",
      "View, patch, replay, or Bulk Auto-Heal Dead-Letter Quarantine payloads",
      "Approve/Reject HITL escalations or force re-extraction (force=true)",
      "Inspect or dispatch ERP Sync Outbox jobs or change tenant rules/schemas",
      "Create/revoke X-API-Key credentials, manage users, or read immutable audit logs",
    ],
  },
  ops_manager: {
    label: "Ops Manager (Triage & Sync Operator)",
    tone: "emerald",
    summary:
      "Operations lead responsible for data hygiene, dead-letter recovery, HITL financial approvals, and keeping downstream ERP / webhook pipelines flowing.",
    canDo: [
      "Everything Field Tech can do, plus CSV / JSONL batch ingestion and redacted exports",
      "Inspect, patch & replay individual Dead-Letter Quarantine items or run Bulk Auto-Heal",
      "Force re-extract insights and Approve / Reject escalations in the HITL Review Queue",
      "Monitor & dispatch ERP Sync Outbox jobs and check per-tenant circuit breaker state",
      "Update confidence/INR thresholds, activate vertical schema templates, rotate webhook secrets, configure sinks/Slack alerts, and view Audit Logs",
    ],
    cannotDo: [
      "Mint, list, or revoke machine-to-machine X-API-Key tokens (/tenant/api-keys)",
      "Create or list workspace operator user accounts (/tenant/users)",
      "Revoke another operator's JWT session token (POST /auth/revoke)",
    ],
  },
  admin: {
    label: "Admin (Full Workspace Control)",
    tone: "indigo",
    summary:
      "Full workspace owner with security, IAM, credential lifecycle, and policy authority alongside all operational triage and ERP dispatch controls.",
    canDo: [
      "Full ingestion, Dead-Letter Quarantine patching, Bulk Auto-Heal, HITL approvals, and ERP Outbox dispatch",
      "Configure extraction confidence cutoffs, INR thresholds, LLM/Ollama providers, and vertical schemas",
      "Configure outbound sinks (HMAC-SHA256 Webhook, Postgres Upsert, Mock) and Slack HITL alerts",
      "Mint, inspect, and revoke scoped X-API-Key tokens for mobile devices and legacy ERP bridges",
      "Provision operator user accounts, revoke active JWT sessions, and audit every action in Audit Logs",
    ],
    cannotDo: [
      "Access events, quarantine rows, search hits, or configs belonging to another tenant_id (strict multi-tenant isolation always enforced)",
    ],
  },
};

const CAPABILITY_MATRIX: Array<{
  capability: string;
  field_tech: boolean;
  ops_manager: boolean;
  admin: boolean;
  endpoint: string;
  minRole: OperatorRole;
}> = [
  {
    capability: "Ingest single field event & view telemetry",
    field_tech: true,
    ops_manager: true,
    admin: true,
    endpoint: "POST /ingest, GET /events, GET /metrics",
    minRole: "field_tech",
  },
  {
    capability: "Hybrid Search (BM25 SKU + Semantic RRF)",
    field_tech: true,
    ops_manager: true,
    admin: true,
    endpoint: "GET /search",
    minRole: "field_tech",
  },
  {
    capability: "Run initial AI extraction on event",
    field_tech: true,
    ops_manager: true,
    admin: true,
    endpoint: "POST /events/{id}/extract",
    minRole: "field_tech",
  },
  {
    capability: "View pending HITL Review Queue items",
    field_tech: true,
    ops_manager: true,
    admin: true,
    endpoint: "GET /review-queue",
    minRole: "field_tech",
  },
  {
    capability: "CSV / JSONL batch upload & redacted export",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "POST /ingest/batch, GET /events/export",
    minRole: "ops_manager",
  },
  {
    capability: "Dead-Letter Quarantine patch, replay & Bulk Auto-Heal",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "GET /quarantine, POST /quarantine/*",
    minRole: "ops_manager",
  },
  {
    capability: "HITL Approve / Reject & force re-extract",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "POST /review-queue/{id}/decision",
    minRole: "ops_manager",
  },
  {
    capability: "ERP Sync Outbox dispatch & circuit breaker",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "GET /erp-sync/outbox, POST /erp-sync/dispatch",
    minRole: "ops_manager",
  },
  {
    capability: "Edit tenant thresholds, schemas, sinks & Slack alerts",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "PUT /tenant/config, PUT /tenant/schemas",
    minRole: "ops_manager",
  },
  {
    capability: "View immutable RBAC Audit Logs",
    field_tech: false,
    ops_manager: true,
    admin: true,
    endpoint: "GET /audit-logs",
    minRole: "ops_manager",
  },
  {
    capability: "Mint/revoke X-API-Keys, manage users & revoke JWTs",
    field_tech: false,
    ops_manager: false,
    admin: true,
    endpoint: "/tenant/api-keys, /tenant/users, /auth/revoke",
    minRole: "admin",
  },
];

const ROLE_RANK: Record<OperatorRole, number> = {
  field_tech: 1,
  ops_manager: 2,
  admin: 3,
};

const PIPELINE_STAGES: Array<{
  step: string;
  title: string;
  icon: typeof Activity;
  tab: ActiveTab;
  cta: string;
  minRole: OperatorRole;
  body: string;
}> = [
  {
    step: "01",
    title: "Idempotent Edge Ingestion",
    icon: Activity,
    tab: "telemetry",
    cta: "Open Telemetry",
    minRole: "field_tech",
    body: "Mobile scanners, field tablets, and ERP bridges post JSON, CSV, or JSONL events. Exact retries with the same idempotency_key + SHA-256 payload_hash return 200 duplicate_ignored; reusing a key with mutated content fails safely with 409 Conflict so silent overwrites never happen.",
  },
  {
    step: "02",
    title: "Zero-Loss Dead-Letter Quarantine",
    icon: AlertTriangle,
    tab: "quarantine",
    cta: "Open Quarantine",
    minRole: "ops_manager",
    body: "Schema-drifted legacy payloads (such as missing site_code or wrong field names) return 202 Accepted and land in Dead-Letter Quarantine instead of dropping. Fix single payloads inline or clear thousands at once with Bulk Auto-Heal rules.",
  },
  {
    step: "03",
    title: "Pre-LLM PII Redaction & Grounded AI",
    icon: Sparkles,
    tab: "telemetry",
    cta: "Inspect Events",
    minRole: "field_tech",
    body: "Phones, emails, and named operator/manager contacts are stripped locally into [REDACTED_PHONE], [REDACTED_EMAIL], and [REDACTED_PERSON] before text reaches any LLM (OpenAI-compatible, local Ollama, or deterministic heuristic fallback). Every extracted evidence_span must exist verbatim in redacted text.",
  },
  {
    step: "04",
    title: "Confidence & Impact HITL Triage",
    icon: CheckSquare,
    tab: "review",
    cta: "Open Review Queue",
    minRole: "field_tech",
    body: "Insights below the tenant's confidence cutoff (default 85%), ungrounded spans, or high-value losses above the INR threshold (default ₹50,000) pause in HITL Review Queue with highlighted evidence and optional Slack Block Kit alerts. Clean insights auto-approve.",
  },
  {
    step: "05",
    title: "Outbox Sync, Hybrid Search & Audit Trail",
    icon: Box,
    tab: "erp",
    cta: "Open ERP Outbox",
    minRole: "ops_manager",
    body: "Approved insights queue in erp_sync_outbox protected by a per-tenant circuit breaker and deliver idempotently via HMAC-SHA256 Webhooks or PostgreSQL Upsert. All events stay searchable via tenant-isolated BM25 + Semantic RRF search and immutable Audit Logs.",
  },
];

export function HelpView({ tenantId, role, operatorEmail, onNavigateTab }: HelpViewProps) {
  const activeProfile = ROLE_PROFILES[role];
  const RoleIcon = role === "admin" ? ShieldCheck : role === "ops_manager" ? KeyRound : Wrench;
  const visibleCapabilities = CAPABILITY_MATRIX.filter(
    (row) => ROLE_RANK[role] >= ROLE_RANK[row.minRole]
  );
  const visibleColumns: OperatorRole[] =
    role === "admin"
      ? ["field_tech", "ops_manager", "admin"]
      : role === "ops_manager"
        ? ["field_tech", "ops_manager"]
        : ["field_tech"];
  const columnHeaders: Record<OperatorRole, string> = {
    field_tech: "Field Tech",
    ops_manager: "Ops Manager",
    admin: "Admin",
  };

  return (
    <div className="space-y-5">
      {/* 1. Active Role & Permissions Summary */}
      <section className="rounded-lg border border-zinc-200/80 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-200/80 pb-4">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-zinc-200 bg-zinc-50 text-zinc-900">
              <RoleIcon className="h-4 w-4" strokeWidth={1.6} />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold text-zinc-900">{activeProfile.label}</h2>
                <Badge tone={activeProfile.tone}>{role}</Badge>
                <Badge tone="neutral" className="font-mono">
                  {tenantId}
                </Badge>
              </div>
              <p className="mt-1 text-xs text-zinc-500">
                Signed in as <span className="font-mono text-zinc-700">{operatorEmail || "operator"}</span>.{" "}
                {activeProfile.summary}
              </p>
            </div>
          </div>
          <Button variant="secondary" size="sm" onClick={() => onNavigateTab("telemetry")}>
            <BookOpen className="h-3.5 w-3.5" strokeWidth={1.5} />
            <span>Back to Telemetry</span>
          </Button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-md border border-emerald-200/80 bg-emerald-50/40 p-3.5">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span>What You Can Do in This Role</span>
            </div>
            <ul className="space-y-1.5 text-xs text-zinc-700">
              {activeProfile.canDo.map((item) => (
                <li key={item} className="flex items-start gap-2">
                  <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-emerald-600" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-md border border-zinc-200/80 bg-zinc-50/70 p-3.5">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-zinc-800">
              <Lock className="h-3.5 w-3.5 text-zinc-500" strokeWidth={1.75} />
              <span>Restricted / Blocked (RBAC Guardrails)</span>
            </div>
            <ul className="space-y-1.5 text-xs text-zinc-600">
              {activeProfile.cannotDo.map((item) => (
                <li key={item} className="flex items-start gap-2">
                  <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-zinc-400" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* 2. End-to-End Pipeline Walkthrough */}
      <section className="rounded-lg border border-zinc-200/80 bg-white p-5">
        <div className="border-b border-zinc-200/80 pb-3">
          <h2 className="text-[13px] font-semibold text-zinc-900">
            How Field Ops &amp; Legacy ERP Sync Copilot Works
          </h2>
          <p className="text-xs text-zinc-500">
            Five deterministic stages bridge unreliable offline field devices with rigid legacy ERP systems.
          </p>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {PIPELINE_STAGES.map((stage) => {
            const Icon = stage.icon;
            return (
              <div
                key={stage.step}
                className="flex flex-col justify-between rounded-lg border border-zinc-200/80 bg-zinc-50/40 p-4"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-semibold text-zinc-400">
                      STAGE {stage.step}
                    </span>
                    <Icon className="h-4 w-4 text-zinc-600" strokeWidth={1.5} />
                  </div>
                  <h3 className="mt-1.5 text-[13px] font-semibold text-zinc-900">{stage.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-zinc-600">{stage.body}</p>
                </div>
                <div className="mt-3 pt-2 border-t border-zinc-200/60">
                  {ROLE_RANK[role] >= ROLE_RANK[stage.minRole] ? (
                    <button
                      type="button"
                      onClick={() => onNavigateTab(stage.tab)}
                      className="text-xs font-medium text-zinc-800 hover:text-zinc-950 underline underline-offset-4 cursor-pointer"
                    >
                      {stage.cta} →
                    </button>
                  ) : (
                    <span className="text-[11px] font-medium text-zinc-400">
                      Managed by Ops Manager / Admin
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. Role Capability Matrix (Scoped to Signed-In Role) */}
      <section className="rounded-lg border border-zinc-200/80 bg-white">
        <div className="border-b border-zinc-200/80 px-5 py-3.5">
          <h2 className="text-[13px] font-semibold text-zinc-900">
            {role === "admin"
              ? "Complete Role & Permission Matrix"
              : role === "ops_manager"
                ? "Ops Manager & Field Capabilities"
                : "Your Field Tech Capabilities"}
          </h2>
          <p className="text-xs text-zinc-500">
            Scoped strictly to what your current <span className="font-mono">{role}</span> role is
            authorized to access server-side.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-zinc-200/80 bg-zinc-50/80 text-[11px] font-medium text-zinc-500">
              <tr>
                <th className="px-4 py-2.5">Capability</th>
                {visibleColumns.map((colRole) => (
                  <th key={colRole} className="px-4 py-2.5 text-center">
                    {columnHeaders[colRole]}
                  </th>
                ))}
                <th className="px-4 py-2.5">API Routes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200/70">
              {visibleCapabilities.map((row) => (
                <tr key={row.capability} className="hover:bg-zinc-50/60">
                  <td className="px-4 py-2.5 font-medium text-zinc-800">{row.capability}</td>
                  {visibleColumns.map((colRole) => {
                    const allowed = row[colRole];
                    const isCurrent = colRole === role;
                    return (
                      <td
                        key={colRole}
                        className={cn("px-4 py-2.5 text-center", isCurrent && "bg-zinc-50/90")}
                      >
                        {allowed ? (
                          <CheckCircle2
                            aria-label="Allowed"
                            className="mx-auto h-4 w-4 text-emerald-600"
                            strokeWidth={1.75}
                          />
                        ) : (
                          <XCircle
                            aria-label="Blocked"
                            className="mx-auto h-4 w-4 text-zinc-300"
                            strokeWidth={1.5}
                          />
                        )}
                      </td>
                    );
                  })}
                  <td className="px-4 py-2.5 font-mono text-[11px] text-zinc-500">{row.endpoint}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 4. Product Capabilities, Guardrails & Creator Playbook */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-zinc-200/80 bg-white p-5">
          <div className="flex items-center gap-2 border-b border-zinc-200/80 pb-3">
            <Search className="h-4 w-4 text-zinc-600" strokeWidth={1.5} />
            <h2 className="text-[13px] font-semibold text-zinc-900">
              Vertical Templates, AI Modes &amp; Guardrails
            </h2>
          </div>
          <dl className="mt-3 space-y-2.5 text-xs">
            <div className="flex justify-between gap-4 border-b border-zinc-100 pb-2">
              <dt className="font-medium text-zinc-600">Vertical Schema Templates</dt>
              <dd className="text-right font-mono text-zinc-900">
                warehouse_shrinkage · field_maintenance · logistics_pod_exception
              </dd>
            </div>
            <div className="flex justify-between gap-4 border-b border-zinc-100 pb-2">
              <dt className="font-medium text-zinc-600">Extraction Providers</dt>
              <dd className="text-right font-mono text-zinc-900">
                heuristic (offline) · ollama (local) · openai
              </dd>
            </div>
            <div className="flex justify-between gap-4 border-b border-zinc-100 pb-2">
              <dt className="font-medium text-zinc-600">Outbound Sinks</dt>
              <dd className="text-right font-mono text-zinc-900">
                HMAC-SHA256 Webhook · Postgres Upsert · Mock
              </dd>
            </div>
            <div className="flex justify-between gap-4 border-b border-zinc-100 pb-2">
              <dt className="font-medium text-zinc-600">Rate Limits &amp; Batch Caps</dt>
              <dd className="text-right tabular-nums font-mono text-zinc-900">
                3,000/min ingest · 30/min batch (500 rows / 1 MB) · 120/min extract
              </dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="font-medium text-zinc-600">Default Monthly Quota</dt>
              <dd className="text-right tabular-nums font-mono text-zinc-900">
                10,000 events/month (configurable up to 10M)
              </dd>
            </div>
          </dl>
        </div>

        <div className="rounded-lg border border-zinc-200/80 bg-white p-5">
          <div className="flex items-center gap-2 border-b border-zinc-200/80 pb-3">
            <Settings className="h-4 w-4 text-zinc-600" strokeWidth={1.5} />
            <h2 className="text-[13px] font-semibold text-zinc-900">
              {role === "field_tech"
                ? "Field Technician Workflow Guide"
                : "Role Walkthrough & Operational Checklist"}
            </h2>
          </div>
          {role === "field_tech" ? (
            <ol className="mt-3 space-y-2 text-xs text-zinc-700">
              <li>
                <span className="font-semibold text-zinc-900">1. Submit single field audits:</span>{" "}
                Use <span className="font-mono">+ Ingest Event</span> to report stock counts, safety
                issues, or equipment faults. Duplicate mobile retries are deduplicated automatically.
              </li>
              <li>
                <span className="font-semibold text-zinc-900">2. Search past incidents:</span> Use{" "}
                <span className="font-mono">Hybrid Search</span> (or <span className="font-mono">⌘K</span>)
                to match exact SKU codes, site codes, or semantic incident descriptions.
              </li>
              <li>
                <span className="font-semibold text-zinc-900">3. Trigger initial AI extraction:</span>{" "}
                Click <span className="font-mono">Extract Insight</span> on any new event to scrub PII
                and generate a grounded structured summary.
              </li>
              <li>
                <span className="font-semibold text-zinc-900">4. Track escalation status:</span> Open{" "}
                <span className="font-mono">HITL Review Queue</span> to check which high-value incidents
                are awaiting manager sign-off.
              </li>
            </ol>
          ) : (
            <ol className="mt-3 space-y-2 text-xs text-zinc-700">
              <li>
                <span className="font-semibold text-zinc-900">1. Trigger all 3 ingest paths:</span> Use{" "}
                <span className="font-mono">+ Ingest Event</span> to test a high-value HITL escalation,
                a routine auto-approved scan, and a drifted payload routed to Quarantine.
              </li>
              <li>
                <span className="font-semibold text-zinc-900">2. Practice recovery flows:</span> Open{" "}
                <span className="font-mono">Dead-Letter Quarantine</span> to patch one row manually or
                clear hundreds with Bulk Auto-Heal, then approve in{" "}
                <span className="font-mono">HITL Review Queue</span> and flush via{" "}
                <span className="font-mono">ERP Sync Outbox</span>.
              </li>
              {role === "admin" && (
                <li>
                  <span className="font-semibold text-zinc-900">3. Verify RBAC &amp; API Keys:</span>{" "}
                  Manage scoped <span className="font-mono">X-API-Key</span> credentials in{" "}
                  <span className="font-mono">Workspace &amp; API Keys</span> and compare{" "}
                  <span className="font-mono">field_tech</span> vs{" "}
                  <span className="font-mono">ops_manager</span> vs <span className="font-mono">admin</span>.
                </li>
              )}
              <li>
                <span className="font-semibold text-zinc-900">
                  {role === "admin" ? "4." : "3."} Know your CLI verification gates:
                </span>{" "}
                Run <span className="font-mono">make check</span>, <span className="font-mono">make eval</span>,{" "}
                <span className="font-mono">make ui-test</span>, and{" "}
                <span className="font-mono">make demo-seed</span> before demos or interviews.
              </li>
            </ol>
          )}
        </div>
      </section>
    </div>
  );
}
