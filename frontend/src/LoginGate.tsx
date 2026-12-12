import { FormEvent, useState } from "react";
import { DemoSession, OperatorRole, demoLogin, passwordLogin } from "./api.ts";

interface LoginGateProps {
  onAuthenticated: (session: DemoSession) => void;
}

interface DemoPreset {
  id: string;
  title: string;
  subtitle: string;
  email: string;
  tenantId: string;
  role: OperatorRole;
}

const DEMO_PRESETS: readonly DemoPreset[] = [
  {
    id: "blr-ops",
    title: "Ops Manager — BLR Retail (default_tenant)",
    subtitle: "Inspect metrics, replay dead-letter quarantine, and approve HITL escalations.",
    email: "ops.blr@fieldops.demo",
    tenantId: "default_tenant",
    role: "ops_manager",
  },
  {
    id: "west-admin",
    title: "Admin — Cold-Chain West (coldchain_west)",
    subtitle: "Full admin rights: configure AI rules, Ollama routing, and API keys.",
    email: "admin.west@coldchain.demo",
    tenantId: "coldchain_west",
    role: "admin",
  },
  {
    id: "field-tech",
    title: "Field Technician — Read/Ingest Only",
    subtitle: "Test RBAC guardrails: ingest & search allowed; approvals and keys blocked.",
    email: "tech01@fieldops.demo",
    tenantId: "default_tenant",
    role: "field_tech",
  },
];

export default function LoginGate({ onAuthenticated }: LoginGateProps) {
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
      setErrorText(err instanceof Error ? err.message : "Failed to sign in.");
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
    <div className="login-shell">
      <div className="login-card">
        <div className="login-brand">
          <div className="brand-mark" aria-hidden="true">
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.4"
            >
              <path d="M12 2L2 7l10 5 10-5-10-5z" />
              <path d="M2 17l10 5 10-5" />
              <path d="M2 12l10 5 10-5" />
            </svg>
          </div>
          <div>
            <h1 className="login-title">Field Ops &amp; Legacy ERP Sync Copilot</h1>
            <p className="subtitle" style={{ margin: "2px 0 0" }}>
              Multi-Tenant Operations Control Plane · Sign in with HS256 Workspace JWT
            </p>
          </div>
        </div>

        <section aria-label="Quick Demo Presets" style={{ marginTop: 20 }}>
          <div className="metric-label" style={{ marginBottom: 8 }}>
            1-Click Demo Workspaces
          </div>
          <div className="preset-list">
            {DEMO_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="preset-btn"
                disabled={submitting}
                onClick={() => void signIn(preset.email, preset.tenantId, preset.role, passcode)}
              >
                <span className="preset-btn-title">{preset.title}</span>
                <span className="preset-btn-sub">{preset.subtitle}</span>
              </button>
            ))}
          </div>
        </section>

        <div className="login-divider">
          <span>or custom workspace session</span>
        </div>

        <form className="login-form" onSubmit={(e) => void handleSubmit(e)}>
          <div className="login-grid">
            <label className="field-group">
              <span>Operator Email</span>
              <input
                type="email"
                name="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label className="field-group">
              <span>Tenant ID</span>
              <input
                type="text"
                name="tenant_id"
                required
                spellCheck={false}
                value={tenantId}
                onChange={(e) => setTenantId(e.target.value)}
              />
            </label>
            <label className="field-group">
              <span>Role</span>
              <select
                name="role"
                value={role}
                onChange={(e) => setRole(e.target.value as OperatorRole)}
              >
                <option value="ops_manager">Ops Manager</option>
                <option value="admin">Admin</option>
                <option value="field_tech">Field Technician</option>
              </select>
            </label>
            <label className="field-group">
              <span>Operator Password (production login)</span>
              <input
                type="password"
                name="password"
                placeholder="Leave blank for Demo Mode"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <label className="field-group">
              <span>Demo Passcode (when required)</span>
              <input
                type="password"
                name="demo_passcode"
                placeholder="Required in JWT demo mode"
                value={passcode}
                onChange={(e) => setPasscode(e.target.value)}
              />
            </label>
          </div>

          {errorText && (
            <div className="inline-alert error" role="alert">
              {errorText}
            </div>
          )}

          <button type="submit" className="primary" style={{ width: "100%" }} disabled={submitting}>
            {submitting ? "Signing in…" : "Sign In to Control Plane"}
          </button>
        </form>
      </div>
    </div>
  );
}
