import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.tsx";

describe("Ops Control Plane E2E Flows", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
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
          new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 })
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
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  it("optimizes API calls, formats labels, and completes all 4 tab flows", async () => {
    const user = userEvent.setup();
    render(<App />);

    // 1. Lazy tab loading: Telemetry initial load fetches only /metrics, /events, and /review-queue?status=all (3 calls)
    await waitFor(() => expect(screen.getAllByText("BLR-WH-01").length).toBeGreaterThanOrEqual(1));
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(screen.getAllByText("Not Extracted").length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole("button", { name: "Extract Insight" }));
    await waitFor(() => expect(screen.getByText(/Freeze SKU bin\./i)).toBeInTheDocument());
    expect(screen.getAllByText("Needs Review").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Inventory Shrinkage")).toBeInTheDocument();

    // Quick Ingest Modal opens & sends preset event
    await user.click(screen.getByRole("button", { name: /\+ Ingest Event/i }));
    await user.click(screen.getByRole("button", { name: "Send Event" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    const searchInput = screen.getByPlaceholderText(/Search SKU-90210/i);
    await user.type(searchInput, "SKU-90210");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(screen.getByText("0.0328")).toBeInTheDocument());

    // 2. Dead-letter quarantine inline helper + replay
    await user.click(screen.getByRole("button", { name: /Dead-Letter Quarantine/i }));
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
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.getByText(/Insight #3 marked Approved/i)).toBeInTheDocument());

    // 4. ERP Sync Outbox dispatch
    await user.click(screen.getByRole("button", { name: /ERP Sync Outbox/i }));
    await waitFor(() => expect(screen.getByText("Pending")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Dispatch to Legacy ERP/i }));
    await waitFor(() =>
      expect(screen.getByText(/ERP dispatch complete: 1 synced/i)).toBeInTheDocument()
    );
  });
});
