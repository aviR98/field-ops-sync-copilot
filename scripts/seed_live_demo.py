"""Seed a live running local FastAPI server with realistic mixed field-ops events."""

import argparse
import random
import time
from typing import Any

import httpx


def _build_demo_events(count: int, seed: int) -> list[tuple[str, dict[str, Any]]]:
    """Build a mix of high-value PII, cooling failure, routine, duplicate, and drifted events."""
    rng = random.Random(seed)  # noqa: S311
    run_tag = int(time.time())
    sites = ("BLR-WH-01", "MUM-ST-14", "DEL-DC-03", "HYD-WH-01", "CHN-ST-02")
    events: list[tuple[str, dict[str, Any]]] = []
    valid_pool: list[dict[str, Any]] = []

    templates: tuple[tuple[str, str], ...] = (
        (
            "hitl_high_value",
            "URGENT shortage SKU-{sku} worth ₹{inr:,}; mgr Priya Nair at +91-98{phone} "
            "(priya.nair@corp.in).",
        ),
        (
            "equipment_failure",
            "CRITICAL: Freezer compressor failed on SKU-{sku} at bay {bay}; "
            "contact Vikram Rao at 98{phone}.",
        ),
        (
            "safety_hazard",
            "Short circuit spark near charging dock; safety hold by supervisor Meera Iyer "
            "+91-99{phone}.",
        ),
        (
            "routine_audit",
            "Routine barcode audit verified normal at bay {bay} for SKU-{sku}; "
            "signed off by Deepa Verma.",
        ),
    )

    for idx in range(count):
        roll = idx % 10
        site = rng.choice(sites)
        sku = rng.randint(10000, 99999)
        bay = rng.randint(1, 14)
        phone = f"{rng.randint(10000000, 99999999)}"
        inr = rng.choice((62000, 75000, 95000, 125000))

        if roll == 9:
            # 10% schema-drifted legacy ERP payloads -> 202 Dead-Letter Quarantine
            drifted: dict[str, Any] = {
                "idempotency_key": f"demo-{run_tag}-drift-{idx:03d}",
                "device_id": f"legacy-as400-{rng.randint(1, 5):02d}",
                "raw_notes": "Missing site_code from unpatched legacy ERP export",
                "payload": {"quantity": -rng.randint(1, 10)},
            }
            events.append(("drifted", drifted))
        elif roll == 8 and valid_pool:
            # 10% duplicate offline retries -> 200 duplicate_ignored
            replay = dict(rng.choice(valid_pool))
            events.append(("duplicate", replay))
        else:
            kind, tmpl = templates[idx % len(templates)]
            payload: dict[str, Any] = {
                "idempotency_key": f"demo-{run_tag}-{idx:03d}",
                "device_id": f"zebra-tc52-{rng.randint(1, 12):02d}",
                "site_code": site,
                "raw_notes": tmpl.format(sku=sku, inr=inr, bay=bay, phone=phone),
                "payload": {"sku": f"SKU-{sku}", "quantity": rng.randint(1, 50)},
            }
            valid_pool.append(payload)
            events.append((kind, payload))

    return events


def parse_args() -> argparse.Namespace:
    """Parse CLI options for live local event seeding."""
    parser = argparse.ArgumentParser(
        description="Send realistic dirty field-ops events to a running local FastAPI server."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="FastAPI base URL.")
    parser.add_argument("--tenant-id", default="default_tenant", help="X-Tenant-ID header value.")
    parser.add_argument("--role", default="ops_manager", help="X-Operator-Role header value.")
    parser.add_argument("--token", default="", help="Optional Bearer JWT token.")
    parser.add_argument("--count", type=int, default=12, help="Number of events to send.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed.")
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Also call POST /events/{id}/extract on newly ingested events.",
    )
    return parser.parse_args()


def main() -> None:
    """Stream demo events to /ingest and optionally run PII-safe extraction."""
    args = parse_args()
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "X-Tenant-ID": args.tenant_id,
        "X-Operator-Role": args.role,
    }
    if args.token.strip():
        headers["Authorization"] = f"Bearer {args.token.strip()}"

    events = _build_demo_events(count=args.count, seed=args.seed)
    summary: dict[str, int] = {
        "ingested": 0,
        "duplicate_ignored": 0,
        "quarantined": 0,
        "extracted": 0,
        "needs_review": 0,
        "auto_approved": 0,
    }

    with httpx.Client(base_url=args.base_url.rstrip("/"), headers=headers, timeout=15.0) as client:
        health = client.get("/health")
        health.raise_for_status()
        print(f"Connected to {args.base_url} ({health.json()['service']})")

        for kind, event in events:
            resp = client.post("/ingest", json=event)
            resp.raise_for_status()
            body = resp.json()
            status = body["status"]
            summary[status] = summary.get(status, 0) + 1

            if status == "ingested":
                event_id = body["record"]["id"]
                print(
                    f"[200 INGESTED] event=#{event_id} kind={kind} "
                    f"site={body['record']['site_code']}"
                )
                if args.extract:
                    ext = client.post(f"/events/{event_id}/extract")
                    ext.raise_for_status()
                    ext_body = ext.json()
                    review_status = ext_body["review_status"]
                    summary["extracted"] += 1
                    summary[review_status] = summary.get(review_status, 0) + 1
                    print(
                        f"  -> [EXTRACTED] insight=#{ext_body['id']} "
                        f"pii_scrubbed={ext_body['pii_redacted_count']} "
                        f"review_status={review_status}"
                    )
            elif status == "duplicate_ignored":
                print(f"[200 DUPLICATE_IGNORED] key={body['idempotency_key']}")
            elif status == "quarantined":
                print(
                    f"[202 QUARANTINED] quarantine=#{body['quarantine_id']} "
                    f"reason={body['error_reason']}"
                )

    print("\n=== Live Demo Seed Summary ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
