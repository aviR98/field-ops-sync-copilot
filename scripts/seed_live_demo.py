"""Seed a live running local FastAPI server with realistic mixed field-ops events."""

import argparse
import random
import sys
import time
from typing import Any

import httpx


def _authenticate_demo_session(
    client: httpx.Client,
    *,
    email: str,
    tenant_id: str,
    role: str,
    passcode: str | None,
) -> str:
    """Authenticate via POST /auth/demo-login and attach Bearer token to client headers."""
    payload: dict[str, Any] = {
        "email": email,
        "tenant_id": tenant_id,
        "role": role,
    }
    if passcode:
        payload["demo_passcode"] = passcode
    auth_resp = client.post("/auth/demo-login", json=payload)
    auth_resp.raise_for_status()
    token = str(auth_resp.json()["access_token"])
    client.headers["Authorization"] = f"Bearer {token}"
    return token


def _post_with_resilience(
    client: httpx.Client,
    path: str,
    *,
    json_body: dict[str, Any] | list[dict[str, Any]] | None,
    auth_params: dict[str, Any],
) -> httpx.Response | None:
    """POST with auto-auth on HTTP 401 and clean handling of HTTP 429 rate/quota limits."""
    did_auth_retry = False
    while True:
        resp = client.post(path, json=json_body) if json_body is not None else client.post(path)
        if resp.status_code == 401 and not did_auth_retry:
            did_auth_retry = True
            _authenticate_demo_session(client, **auth_params)
            continue
        if resp.status_code == 429:
            detail = ""
            try:
                detail = str(resp.json().get("detail", ""))
            except ValueError:
                detail = resp.text
            if "quota exceeded" in detail.lower():
                print(f"\n[STOPPED - HTTP 429] {detail}", file=sys.stderr)
                return None
            retry_after = int(resp.headers.get("Retry-After", "60") or "60")
            wait_seconds = max(1, min(retry_after, 65))
            print(
                f"  [RATE LIMIT 429] Waiting {wait_seconds}s before retrying {path}...",
                flush=True,
            )
            time.sleep(wait_seconds)
            continue
        resp.raise_for_status()
        return resp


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
    parser.add_argument(
        "--email",
        default="ops@fieldops.local",
        help="Email used if auto-authenticating via POST /auth/demo-login.",
    )
    parser.add_argument(
        "--passcode",
        default="",
        help="Optional DEMO_PASSCODE when auto-authenticating via POST /auth/demo-login.",
    )
    parser.add_argument("--count", type=int, default=12, help="Number of events to send.")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1,
        help="Events per HTTP request (1 = /ingest, 2..500 = fast /ingest/batch chunks).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed.")
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Also call POST /events/{id}/extract on newly ingested events.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print every event line even when --count > 50.",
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
    verbose = args.verbose or args.count <= 50
    batch_size = max(1, min(args.batch_size, 500))
    if args.batch_size > 500:
        print("Notice: clamping --batch-size to server limit of 500 events/request.")
    if batch_size > 1 and args.extract:
        print("Notice: --extract is skipped when --batch-size > 1 (use UI/API per-event extract).")

    auth_params: dict[str, Any] = {
        "email": args.email,
        "tenant_id": args.tenant_id,
        "role": args.role,
        "passcode": args.passcode.strip() or None,
    }
    summary: dict[str, int] = {
        "ingested": 0,
        "duplicate_ignored": 0,
        "conflicts": 0,
        "quarantined": 0,
        "extracted": 0,
        "needs_review": 0,
        "auto_approved": 0,
    }

    try:
        with httpx.Client(
            base_url=args.base_url.rstrip("/"),
            headers=headers,
            timeout=30.0 if batch_size > 1 else 15.0,
        ) as client:
            health = client.get("/health")
            health.raise_for_status()
            print(f"Connected to {args.base_url} ({health.json()['service']})")

            if batch_size > 1:
                raw_events = [event for _, event in events]
                sent = 0
                for start in range(0, len(raw_events), batch_size):
                    chunk = raw_events[start : start + batch_size]
                    resp = _post_with_resilience(
                        client,
                        "/ingest/batch",
                        json_body=chunk,
                        auth_params=auth_params,
                    )
                    if resp is None:
                        break
                    batch_body = resp.json()
                    summary["ingested"] += int(batch_body.get("ingested", 0))
                    summary["duplicate_ignored"] += int(batch_body.get("duplicate_ignored", 0))
                    summary["conflicts"] += int(batch_body.get("conflicts", 0))
                    summary["quarantined"] += int(batch_body.get("quarantined", 0))
                    sent += len(chunk)
                    if verbose or sent == len(raw_events) or sent % (batch_size * 5) == 0:
                        print(
                            f"  Batch progress: {sent}/{len(raw_events)} "
                            f"(ingested={summary['ingested']}, "
                            f"duplicate_ignored={summary['duplicate_ignored']}, "
                            f"quarantined={summary['quarantined']})",
                            flush=True,
                        )
            else:
                for idx, (kind, event) in enumerate(events, start=1):
                    resp = _post_with_resilience(
                        client,
                        "/ingest",
                        json_body=event,
                        auth_params=auth_params,
                    )
                    if resp is None:
                        break
                    body = resp.json()
                    status = body["status"]
                    summary[status] = summary.get(status, 0) + 1

                    if status == "ingested":
                        event_id = body["record"]["id"]
                        if verbose:
                            print(
                                f"[200 INGESTED] event=#{event_id} kind={kind} "
                                f"site={body['record']['site_code']}"
                            )
                        if args.extract:
                            ext = _post_with_resilience(
                                client,
                                f"/events/{event_id}/extract",
                                json_body=None,
                                auth_params=auth_params,
                            )
                            if ext is None:
                                break
                            ext_body = ext.json()
                            review_status = ext_body["review_status"]
                            summary["extracted"] += 1
                            summary[review_status] = summary.get(review_status, 0) + 1
                            if verbose:
                                print(
                                    f"  -> [EXTRACTED] insight=#{ext_body['id']} "
                                    f"pii_scrubbed={ext_body['pii_redacted_count']} "
                                    f"review_status={review_status}"
                                )
                    elif status == "duplicate_ignored" and verbose:
                        print(f"[200 DUPLICATE_IGNORED] key={body['idempotency_key']}")
                    elif status == "quarantined" and verbose:
                        print(
                            f"[202 QUARANTINED] quarantine=#{body['quarantine_id']} "
                            f"reason={body['error_reason']}"
                        )

                    if not verbose and idx % 250 == 0:
                        print(
                            f"  Progress: {idx}/{len(events)} sent "
                            f"(ingested={summary['ingested']}, "
                            f"quarantined={summary['quarantined']})",
                            flush=True,
                        )
    except httpx.ConnectError:
        print(
            f"Cannot reach {args.base_url}. Start the backend first with: make run",
            file=sys.stderr,
        )
        sys.exit(1)
    except httpx.HTTPStatusError as exc:
        print(
            f"HTTP {exc.response.status_code} from {exc.request.url}: {exc.response.text}",
            file=sys.stderr,
        )
        sys.exit(1)

    print("\n=== Live Demo Seed Summary ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
