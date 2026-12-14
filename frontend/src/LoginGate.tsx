import {
  ArrowRight,
  Building2,
  ChevronDown,
  ChevronUp,
  KeyRound,
  Layers,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { FormEvent, useState } from "react";
import { DemoSession, OperatorRole, demoLogin, passwordLogin } from "./api.ts";
import { Badge } from "./components/ui/Badge.tsx";
import { Button } from "./components/ui/Button.tsx";

interface LoginGateProps {
  onAuthenticated: (session: DemoSession) => void;
  sessionNotice?: string | null;
}

interface DemoPreset {
  id: string;
  title: string;
  subtitle: string;
  email: string;
  tenantId: string;
  role: OperatorRole;
  badgeLabel: string;
  badgeTone: "emerald" | "indigo" | "neutral";
  icon: typeof ShieldCheck;
}

const DEMO_PRESETS: readonly DemoPreset[] = [
  {
    id: "blr-ops",
    title: "Ops Manager — BLR Retail (default_tenant)",
    subtitle: "Full triage, Dead-Letter Quarantine & HITL approvals",
    email: "ops.blr@fieldops.demo",
    tenantId: "default_tenant",
    role: "ops_manager",
    badgeLabel: "Ops Manager",
    badgeTone: "emerald",
    icon: Building2,
  },
  {
    id: "west-admin",
    title: "Admin — Cold-Chain West (coldchain_west)",
    subtitle: "Workspace policies, AI/Ollama sinks & API keys",
    email: "admin.west@coldchain.demo",
    tenantId: "coldchain_west",
    role: "admin",
    badgeLabel: "Admin",
    badgeTone: "indigo",
    icon: ShieldCheck,
  },
  {
    id: "field-tech",
    title: "Field Technician — Read/Ingest Only",
    subtitle: "Mobile event ingest, Hybrid Search & AI extract",
    email: "tech01@fieldops.demo",
    tenantId: "default_tenant",
    role: "field_tech",
    badgeLabel: "Field Tech",
    badgeTone: "neutral",
    icon: Wrench,
  },
];

export default function LoginGate({ onAuthenticated, sessionNotice }: LoginGateProps) {
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [email, setEmail] = useState("ops.blr@fieldops.demo");
  const [tenantId, setTenantId] = useState("default_tenant");
  const [role, setRole] = useState<OperatorRole>("ops_manager");
  const [password, setPassword] = useState("");
  const [passcode, setPasscode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  async function signIn(
    nextEmail: string,
    nextTenant: string,
    nextRole: OperatorRole,
    nextPasscode?: string
  ) {
    setErrorText(null);
    setSubmitting(true);
    try {
      const session = await demoLogin(nextEmail.trim(), nextTenant.trim(), nextRole, nextPasscode);
      onAuthenticated(session);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to sign in.";
      setErrorText(message);
      if (message.toLowerCase().includes("passcode")) {
        setShowCustomForm(true);
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!email.trim() || !tenantId.trim()) {
      setErrorText("Email and Tenant ID are required.");
      return;
    }
    if (password.trim()) {
      setErrorText(null);
      setSubmitting(true);
      try {
        const session = await passwordLogin(email.trim(), password, tenantId.trim());
        onAuthenticated(session);
      } catch (err) {
        setErrorText(err instanceof Error ? err.message : "Failed to sign in.");
      } finally {
        setSubmitting(false);
      }
      return;
    }
    await signIn(email, tenantId, role, passcode);
  }

  return (
    <div className="bg-dot-grid flex min-h-screen items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-lg rounded-xl border border-zinc-200/90 bg-white p-6 shadow-sm sm:p-7">
        <div className="flex items-center justify-between gap-3 border-b border-zinc-200/80 pb-4">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-zinc-900 text-white">
              <Layers className="h-4 w-4" strokeWidth={1.75} />
            </div>
            <div>
              <h1 className="text-sm font-semibold tracking-tight text-zinc-900">
                Field Ops &amp; Legacy ERP Sync Copilot
              </h1>
              <p className="text-xs text-zinc-500">Pick a role below to enter the live demo</p>
            </div>
          </div>
          <Badge tone="emerald">Live Demo</Badge>
        </div>

        {sessionNotice && (
          <div
            role="status"
            className="mt-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800"
          >
            {sessionNotice}
          </div>
        )}

        <section aria-label="Quick Demo Presets" className="mt-5">
          <div className="mb-2.5 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            1-Click Demo Workspaces
          </div>
          <div className="grid gap-2.5">
            {DEMO_PRESETS.map((preset) => {
              const Icon = preset.icon;
              return (
                <button
                  key={preset.id}
                  type="button"
                  disabled={submitting}
                  onClick={() =>
                    void signIn(preset.email, preset.tenantId, preset.role, passcode)
                  }
                  className="group flex w-full items-center justify-between gap-3 rounded-lg border border-zinc-200/80 bg-zinc-50/60 px-3.5 py-3 text-left transition-all hover:border-zinc-400 hover:bg-white cursor-pointer disabled:opacity-60"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-zinc-200 bg-white text-zinc-700">
                      <Icon className="h-4 w-4" strokeWidth={1.5} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[13px] font-semibold text-zinc-900">
                          {preset.title}
                        </span>
                        <Badge tone={preset.badgeTone}>{preset.badgeLabel}</Badge>
                      </div>
                      <p className="mt-0.5 text-xs text-zinc-500">{preset.subtitle}</p>
                    </div>
                  </div>
                  <ArrowRight
                    className="h-4 w-4 shrink-0 text-zinc-400 transition-transform group-hover:translate-x-0.5 group-hover:text-zinc-900"
                    strokeWidth={1.5}
                  />
                </button>
              );
            })}
          </div>
        </section>

        {errorText && (
          <div
            role="alert"
            className="mt-4 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
          >
            {errorText}
          </div>
        )}

        <div className="mt-5 border-t border-zinc-200/80 pt-3.5">
          <button
            type="button"
            aria-expanded={showCustomForm}
            onClick={() => setShowCustomForm((open) => !open)}
            className="flex w-full items-center justify-between text-xs font-medium text-zinc-500 hover:text-zinc-900 cursor-pointer"
          >
            <span>Custom tenant, role, or production password login</span>
            {showCustomForm ? (
              <ChevronUp className="h-3.5 w-3.5" strokeWidth={1.5} />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" strokeWidth={1.5} />
            )}
          </button>

          {showCustomForm && (
            <form className="mt-4 space-y-3" onSubmit={(e) => void handleSubmit(e)}>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Operator Email</span>
                  <input
                    type="email"
                    name="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>
                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Tenant ID</span>
                  <input
                    type="text"
                    name="tenant_id"
                    required
                    spellCheck={false}
                    value={tenantId}
                    onChange={(e) => setTenantId(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 font-mono text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>
                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Role</span>
                  <select
                    name="role"
                    value={role}
                    onChange={(e) => setRole(e.target.value as OperatorRole)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  >
                    <option value="ops_manager">Ops Manager</option>
                    <option value="admin">Admin</option>
                    <option value="field_tech">Field Technician</option>
                  </select>
                </label>
                <label className="block space-y-1 text-xs font-medium text-zinc-700">
                  <span>Password (optional)</span>
                  <input
                    type="password"
                    name="password"
                    placeholder="Leave blank for Demo"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>
                <label className="block space-y-1 text-xs font-medium text-zinc-700 sm:col-span-2">
                  <span className="inline-flex items-center gap-1">
                    <KeyRound className="h-3 w-3 text-zinc-400" strokeWidth={1.5} />
                    Demo Passcode (if configured)
                  </span>
                  <input
                    type="password"
                    name="demo_passcode"
                    placeholder="Optional unless server requires DEMO_PASSCODE"
                    value={passcode}
                    onChange={(e) => setPasscode(e.target.value)}
                    className="h-8 w-full rounded-md border border-zinc-200/90 bg-white px-2.5 text-[13px] text-zinc-900 outline-none focus:border-zinc-900"
                  />
                </label>
              </div>

              <Button type="submit" variant="primary" className="w-full h-9" disabled={submitting}>
                {submitting ? "Signing in…" : "Sign In with Custom Session"}
              </Button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
