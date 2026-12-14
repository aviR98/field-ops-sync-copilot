import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.tsx";

describe("Ops Control Plane E2E Flows", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    window.history.replaceState({}, "", "/");
    const sampleInsight = {
      id: 3,
      event_id: 10,
      tenant_id: "default_tenant",
      redacted_notes: "URGENT shortage SKU-90210 worth ₹75,000; [REDACTED_PHONE]",
      pii_redacted_count: 1,
      structured_data: {
        incident_category: "inventory_shrinkage",
        urgency: "high",
        sku_codes: ["SKU-90210"],
        estimated_financial_impact_inr: 75000,
        recommended_action: "Freeze SKU bin.",
        evidence_spans: ["shortage SKU-90210"],
        confidence_score: 0.9,
        requires_human_review: true,
      },
      confidence_score: 0.9,
      review_status: "needs_review",
      created_at: "2026-12-12T10:00:00+00:00",
      reviewed_at: null,
    };

    let extracted = false;
    fetchMock.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/metrics")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tenant_id: "default_tenant",
              processed_events_total: 2,
              quarantined_open_total: 1,
              quarantined_replayed_total: 0,
              insights_total: 1,
              insights_needs_review_total: 1,
              insights_auto_approved_total: 0,
              insights_approved_total: 0,
              insights_rejected_total: 0,
              total_pii_redacted: 2,
              erp_pending_total: 1,
              erp_synced_total: 0,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes("/events?")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 10,
                  tenant_id: "default_tenant",
                  idempotency_key: "evt-ui-10",
                  device_id: "zebra-01",
                  site_code: "BLR-WH-01",
                  raw_notes: "Compressor outage SKU-90210",
                  payload: {},
                  ingested_at: "2026-12-12T10:00:00+00:00",
                },
              ],
              total: 1,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes("/events/10/extract") && method === "POST") {
        extracted = true;
        return Promise.resolve(new Response(JSON.stringify(sampleInsight), { status: 200 }));
      }
      if (url.includes("/search?")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              hits: [
                {
                  event_id: 10,
                  tenant_id: "default_tenant",
                  idempotency_key: "evt-ui-10",
                  site_code: "BLR-WH-01",
                  device_id: "zebra-01",
                  lexical_score: 5.5,
                  semantic_score: 0.88,
                  rrf_score: 0.0328,
                  redacted_snippet: "Compressor outage SKU-90210",
                },
              ],
              total: 1,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes("/quarantine?")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 7,
                  tenant_id: "default_tenant",
                  raw_payload: { idempotency_key: "evt-bad-7", device_id: "legacy-1" },
                  error_reason: "site_code: Field required",
                  source_hint: "device_id=legacy-1",
                  status: "quarantined",
                  created_at: "2026-12-12T10:00:00+00:00",
                  replayed_at: null,
                },
              ],
              total: 1,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/quarantine/7/replay") && method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ status: "replayed", quarantine_id: 7 }), { status: 200 })
        );
      }
      if (url.includes("status=all")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: extracted ? [sampleInsight] : [],
              total: extracted ? 1 : 0,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes("/review-queue?")) {
        return Promise.resolve(
          new Response(JSON.stringify({ items: [sampleInsight], total: 1 }), { status: 200 })
        );
      }
      if (url.endsWith("/review-queue/3/decision") && method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ id: 3, review_status: "approved" }), { status: 200 })
        );
      }
      if (url.includes("/erp-sync/outbox")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 5,
                  tenant_id: "default_tenant",
                  insight_id: 3,
                  event_id: 10,
                  target_system: "legacy_erp",
                  idempotency_key: "erp-evt-ui-10",
                  erp_payload: {},
                  status: "pending",
                  attempt_count: 0,
                  max_attempts: 3,
                  last_error: null,
                  external_erp_ref: null,
                  created_at: "2026-12-12T10:00:00+00:00",
                  synced_at: null,
                },
              ],
              total: 1,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/auth/demo-login") && method === "POST") {
        const parsedBody = JSON.parse(String(init?.body ?? "{}")) as {
          email: string;
          tenant_id: string;
          role: string;
        };
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: `jwt-${parsedBody.role}-${parsedBody.tenant_id}`,
              token_type: "bearer",
              expires_in: 86400,
              user: {
                email: parsedBody.email,
                tenant_id: parsedBody.tenant_id,
                role: parsedBody.role,
              },
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/ingest/batch") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              total: 2,
              ingested: 2,
              duplicate_ignored: 0,
              conflicts: 0,
              quarantined: 0,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/quarantine/bulk-heal") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({ matched: 1, replayed: 1, still_quarantined: 0 }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/config") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tenant_id: "default_tenant",
              display_name: "BLR Retail",
              auto_approve_confidence: 0.85,
              financial_escalation_threshold_inr: 50000,
              llm_provider: "heuristic",
              erp_webhook_url: null,
              sink_type: "webhook",
              webhook_signing_secret: "whsec_••••••••_123",
              revealed_webhook_signing_secret: null,
              target_postgres_dsn: null,
              has_target_postgres_dsn: false,
              target_table_name: "synced_work_orders",
              slack_alert_webhook_url: "https://hooks.slack.com/services/T00/B00/XYZ",
              monthly_event_quota: 10000,
              updated_at: "2026-12-12T10:00:00+00:00",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/usage") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tenant_id: "coldchain_west",
              billing_month: "2026-12",
              events_ingested: 42,
              events_quarantined: 3,
              ai_extractions: 40,
              erp_dispatches: 38,
              monthly_event_quota: 10000,
              utilization_pct: 0.42,
              updated_at: "2026-12-12T10:00:00+00:00",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/schemas") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              active_schema: {
                id: 1,
                tenant_id: "coldchain_west",
                template_key: "warehouse_shrinkage",
                name: "Warehouse Shrinkage & Inventory Audit",
                description: "Warehouse shrinkage schema.",
                json_schema: {},
                is_active: true,
                updated_at: "2026-12-12T10:00:00+00:00",
              },
              available_templates: [
                {
                  template_key: "warehouse_shrinkage",
                  name: "Warehouse Shrinkage & Inventory Audit",
                  description: "SKU codes and INR shrinkage impact.",
                  json_schema: {},
                },
                {
                  template_key: "field_maintenance",
                  name: "Field Asset Maintenance & CMMS Dispatch",
                  description: "Asset ID, fault code, and parts required.",
                  json_schema: {},
                },
                {
                  template_key: "logistics_pod_exception",
                  name: "Logistics POD Exception & Freight Claims",
                  description: "AWB ID, carrier name, and freight claim INR.",
                  json_schema: {},
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/schemas") && method === "PUT") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              active_schema: {
                id: 2,
                tenant_id: "coldchain_west",
                template_key: "field_maintenance",
                name: "Field Asset Maintenance & CMMS Dispatch",
                description: "Asset ID, fault code, and parts required.",
                json_schema: {},
                is_active: true,
                updated_at: "2026-12-12T10:05:00+00:00",
              },
              available_templates: [
                {
                  template_key: "warehouse_shrinkage",
                  name: "Warehouse Shrinkage & Inventory Audit",
                  description: "SKU codes and INR shrinkage impact.",
                  json_schema: {},
                },
                {
                  template_key: "field_maintenance",
                  name: "Field Asset Maintenance & CMMS Dispatch",
                  description: "Asset ID, fault code, and parts required.",
                  json_schema: {},
                },
                {
                  template_key: "logistics_pod_exception",
                  name: "Logistics POD Exception & Freight Claims",
                  description: "AWB ID, carrier name, and freight claim INR.",
                  json_schema: {},
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/config/rotate-signing-secret") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tenant_id: "coldchain_west",
              display_name: "Cold-Chain West",
              auto_approve_confidence: 0.85,
              financial_escalation_threshold_inr: 50000,
              llm_provider: "heuristic",
              erp_webhook_url: null,
              sink_type: "webhook",
              webhook_signing_secret: "whsec_••••••••_999",
              revealed_webhook_signing_secret: "whsec_rotated_secret_999",
              target_postgres_dsn: null,
              has_target_postgres_dsn: false,
              target_table_name: "synced_work_orders",
              slack_alert_webhook_url: null,
              monthly_event_quota: 10000,
              updated_at: "2026-12-12T10:06:00+00:00",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/test-alert") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({ delivered: true, detail: "Test alert delivered" }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/config") && method === "PUT") {
        const upd = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tenant_id: "default_tenant",
              ...upd,
              updated_at: "2026-12-12T10:05:00+00:00",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/api-keys") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: 9,
                tenant_id: "coldchain_west",
                key_prefix: "fops_live_abc12",
                label: "scanner-fleet",
                role: "field_tech",
                is_active: true,
                created_at: "2026-12-12T10:00:00+00:00",
              },
            ]),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/tenant/api-keys") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              api_key: "fops_live_secret_token_once",
              record: {
                id: 11,
                tenant_id: "coldchain_west",
                key_prefix: "fops_live_secret",
                label: "dock-scanner",
                role: "field_tech",
                is_active: true,
                created_at: "2026-12-12T10:02:00+00:00",
              },
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/erp-sync/dispatch") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              processed: 1,
              synced: 1,
              retried: 0,
              failed: 0,
              skipped_circuit_open: 0,
              circuit_state: "closed",
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  it("completes Demo Login Gate, lazy tab flows, bulk heal, batch upload, and workspace settings", async () => {
    const user = userEvent.setup();
    render(<App />);

    // 0. Starts at clean Demo Login Gate (custom form collapsed by default) -> 1-click preset signs in
    expect(screen.getByText(/1-Click Demo Workspaces/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Operator Email")).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: /Custom tenant, role, or production password login/i })
    );
    expect(screen.getByLabelText("Operator Email")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Ops Manager — BLR Retail/i }));

    // 1. Lazy tab loading: Telemetry initial load fetches 1 login + 3 data calls = 4 calls total
    await waitFor(() => expect(screen.getAllByText("BLR-WH-01").length).toBeGreaterThanOrEqual(1));
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(screen.getAllByText("Not Extracted").length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole("button", { name: "Extract Insight" }));
    await waitFor(() => expect(screen.getByText(/Freeze SKU bin\./i)).toBeInTheDocument());
    expect(screen.getAllByText("Needs Review").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Inventory Shrinkage")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close drawer" }));

    // Quick Ingest Modal opens & sends preset event
    await user.click(screen.getByRole("button", { name: /\+ Ingest Event/i }));
    await user.click(screen.getByRole("button", { name: "Send Event" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // CSV/JSONL batch upload works
    const fileInput = screen.getByLabelText("Upload CSV or JSONL batch");
    const csvFile = new File(
      ["idempotency_key,device_id,site_code,raw_notes,payload\nc1,d1,BLR-WH-01,OK,{}\n"],
      "audit.csv",
      { type: "text/csv" }
    );
    await user.upload(fileInput, csvFile);
    await waitFor(() =>
      expect(screen.getByText(/Batch upload complete: 2 rows/i)).toBeInTheDocument()
    );

    const searchInput = screen.getByPlaceholderText(/Search SKU-90210/i);
    await user.type(searchInput, "SKU-90210");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(screen.getByText("0.0328")).toBeInTheDocument());

    // 2. Dead-letter quarantine: Bulk Auto-Heal + slide-over QuarantineDrawer Patch & Replay
    await user.click(screen.getByRole("button", { name: /Dead-Letter Quarantine/i }));
    await user.click(screen.getByRole("button", { name: /Run Bulk Auto-Heal/i }));
    await waitFor(() =>
      expect(screen.getByText(/Bulk auto-heal: 1 of 1 replayed/i)).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: /Inspect & Patch/i }));
    const editor = screen.getByLabelText("Quarantine JSON 7");
    fireEvent.change(editor, {
      target: {
        value: JSON.stringify({
          idempotency_key: "evt-bad-7",
          device_id: "legacy-1",
          site_code: "MUM-ST-14",
        }),
      },
    });
    await user.click(screen.getByRole("button", { name: /Patch & Replay/i }));
    await waitFor(() =>
      expect(screen.getByText(/Quarantine #7 patched and replayed/i)).toBeInTheDocument()
    );

    // 3. HITL Review Queue evidence highlight + approve
    await user.click(screen.getByRole("button", { name: /HITL Review Queue/i }));
    const marks = screen.getAllByText("shortage SKU-90210").filter((el) => el.tagName === "MARK");
    expect(marks.length).toBeGreaterThanOrEqual(1);
    await user.click(screen.getByRole("button", { name: /Approve & Queue ERP Sync/i }));
    await waitFor(() => expect(screen.getByText(/Insight #3 marked Approved/i)).toBeInTheDocument());

    // 4. ERP Sync Outbox dispatch
    await user.click(screen.getByRole("button", { name: /ERP Sync Outbox/i }));
    await waitFor(() => expect(screen.getByText("Pending")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Dispatch to Legacy ERP/i }));
    await waitFor(() =>
      expect(screen.getByText(/ERP dispatch complete: 1 synced/i)).toBeInTheDocument()
    );

    // 5. Switch to Admin workspace -> configure policy & mint API key
    await user.click(screen.getByRole("button", { name: /Sign Out \/ Switch Workspace/i }));
    await waitFor(() => expect(screen.getByText(/1-Click Demo Workspaces/i)).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Admin — Cold-Chain West/i }));
    await waitFor(() => expect(screen.getAllByText("BLR-WH-01").length).toBeGreaterThanOrEqual(1));

    await user.click(screen.getByRole("button", { name: /Workspace & API Keys/i }));
    await waitFor(() =>
      expect(screen.getByLabelText("Financial Escalation Threshold (INR)")).toHaveValue(50000)
    );
    expect(screen.getByText(/42 \/ 10000/i)).toBeInTheDocument();
    expect(screen.getByText(/whsec_••••••••_123/i)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /Activate Field Asset Maintenance & CMMS Dispatch/i })
    );
    await waitFor(() =>
      expect(screen.getByText(/Active extraction template switched/i)).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: /Rotate Secret/i }));
    await waitFor(() =>
      expect(screen.getByText(/whsec_rotated_secret_999/i)).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: /Send Test Alert/i }));
    await waitFor(() =>
      expect(screen.getByText(/Test alert delivered/i)).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: /Save Workspace Policy/i }));
    await waitFor(() =>
      expect(screen.getByText(/Workspace extraction & sink policy saved/i)).toBeInTheDocument()
    );

    await user.type(screen.getByLabelText("New API key label"), "dock-scanner");
    await user.click(screen.getByRole("button", { name: /Generate API Key/i }));
    await waitFor(() =>
      expect(screen.getByText("fops_live_secret_token_once")).toBeInTheDocument()
    );

    // 6. Help & Role Guide renders active role permissions, pipeline stages, and RBAC matrix
    await user.click(screen.getByRole("button", { name: /Help & Role Guide/i }));
    await waitFor(() =>
      expect(screen.getByText(/Admin \(Full Workspace Control\)/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/How Field Ops & Legacy ERP Sync Copilot Works/i)).toBeInTheDocument();
    expect(screen.getByText(/Complete Role & Permission Matrix/i)).toBeInTheDocument();
  });

  it("clears stale session and returns to LoginGate on HTTP 401", async () => {
    window.sessionStorage.setItem(
      "field_ops_demo_session",
      JSON.stringify({
        access_token: "stale-jwt-token",
        token_type: "bearer",
        expires_in: 3600,
        user: {
          email: "ops.blr@fieldops.demo",
          tenant_id: "default_tenant",
          role: "ops_manager",
        },
      })
    );
    fetchMock.mockImplementation(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({ detail: "Invalid or expired Bearer token: Signature verification failed" }),
          { status: 401 }
        )
      )
    );

    render(<App />);
    await waitFor(() =>
      expect(
        screen.getByText(/Your session expired or the backend restarted/i)
      ).toBeInTheDocument()
    );
    expect(window.sessionStorage.getItem("field_ops_demo_session")).toBeNull();
  });

  it("hides higher-privilege tabs, controls, and permission rows for field_tech and ops_manager", async () => {
    const user = userEvent.setup();
    render(<App />);

    // 1. Sign in as Field Technician
    await user.click(screen.getByRole("button", { name: /Field Technician — Read\/Ingest Only/i }));
    await waitFor(() => expect(screen.getByText("evt-ui-10")).toBeInTheDocument());

    expect(screen.queryByRole("button", { name: /Dead-Letter Quarantine/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /ERP Sync Outbox/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Upload CSV or JSONL batch")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Logout" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Help & Role Guide/i }));
    await waitFor(() =>
      expect(screen.getByText(/Your Field Tech Capabilities/i)).toBeInTheDocument()
    );
    expect(screen.queryByText(/Complete Role & Permission Matrix/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Ops Manager" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Admin" })).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Dead-Letter Quarantine patch, replay & Bulk Auto-Heal/i)
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Mint\/revoke X-API-Keys, manage users & revoke JWTs/i)
    ).not.toBeInTheDocument();

    // 2. Switch to Ops Manager and verify Admin-only API Keys section & Admin matrix rows are hidden
    await user.click(screen.getByRole("button", { name: /Sign Out \/ Switch Workspace/i }));
    await waitFor(() => expect(screen.getByText(/1-Click Demo Workspaces/i)).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Ops Manager — BLR Retail/i }));
    await waitFor(() => expect(screen.getByText("evt-ui-10")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: /Workspace & Policy/i }));
    await waitFor(() =>
      expect(screen.getByLabelText("Financial Escalation Threshold (INR)")).toHaveValue(50000)
    );
    expect(screen.queryByText(/Scoped Ingestion & ERP API Keys/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Help & Role Guide/i }));
    await waitFor(() =>
      expect(screen.getByText(/Ops Manager & Field Capabilities/i)).toBeInTheDocument()
    );
    expect(screen.queryByRole("columnheader", { name: "Admin" })).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Mint\/revoke X-API-Keys, manage users & revoke JWTs/i)
    ).not.toBeInTheDocument();
  });
});
