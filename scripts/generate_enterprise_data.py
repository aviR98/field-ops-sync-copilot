"""Generate a 10,000-record dirty enterprise field-ops dataset and run ingestion benchmarks."""

import argparse
import json
import logging
import random
import sys
import tempfile
import time
from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from faker import Faker
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db import create_sqlalchemy_engine, get_db, init_db  # noqa: E402
from app.main import app  # noqa: E402

SITE_CODES: tuple[str, ...] = (
    "BLR-WH-01",
    "BLR-WH-02",
    "BLR-WH-03",
    "BLR-ST-04",
    "BLR-DC-05",
    "MUM-WH-11",
    "MUM-WH-12",
    "MUM-ST-13",
    "MUM-ST-14",
    "MUM-DC-15",
    "DEL-WH-01",
    "DEL-ST-02",
    "DEL-DC-03",
    "DEL-WH-04",
    "DEL-ST-05",
    "HYD-WH-01",
    "HYD-ST-02",
    "HYD-DC-03",
    "HYD-WH-04",
    "HYD-ST-05",
    "CHN-WH-01",
    "CHN-ST-02",
    "CHN-DC-03",
    "CHN-WH-04",
    "CHN-ST-05",
)

DEVICE_MODELS: tuple[str, ...] = (
    "zebra-tc52",
    "zebra-mc9300",
    "ipad-rugged",
    "honeywell-ct60",
    "android-field-tab",
)

ESCALATION_KEYWORDS: tuple[str, ...] = (
    "URGENT",
    "CRITICAL",
    "P1 ESCALATION",
    "SAFETY HOLD",
    "SLA BREACH RISK",
)

CLEAN_ACTIONS: tuple[str, ...] = (
    "Completed routine barcode scanner calibration on bay",
    "Verified cold-chain pallet seal integrity at dock",
    "Replaced worn thermal label printer roller at station",
    "Completed cycle count reconciliation for aisle",
    "Inspected forklift charging bay safety interlock at zone",
)


@dataclass(frozen=True)
class BenchmarkReport:
    """Summary metrics from replaying a stratified batch against FastAPI /ingest."""

    total_events: int
    ingested_count: int
    expected_duplicates: int
    caught_duplicates: int
    expected_corrupted: int
    quarantined_corrupted: int
    unexpected_responses: int
    elapsed_seconds: float
    throughput_eps: float

    @property
    def duplicate_catch_rate(self) -> float:
        """Percentage of duplicate retries caught by idempotency checks."""
        if self.expected_duplicates == 0:
            return 100.0
        return (self.caught_duplicates / self.expected_duplicates) * 100.0

    @property
    def quarantine_catch_rate(self) -> float:
        """Percentage of corrupted/schema-drifted rows routed to HTTP 202 quarantine."""
        if self.expected_corrupted == 0:
            return 100.0
        return (self.quarantined_corrupted / self.expected_corrupted) * 100.0


def _build_clean_event(
    idx: int,
    rng: random.Random,
    fake: Faker,
    base_time: datetime,
) -> dict[str, Any]:
    """Create a well-formed field audit event."""
    site = rng.choice(SITE_CODES)
    device = f"{rng.choice(DEVICE_MODELS)}-{rng.randint(1, 30):02d}"
    sku = f"SKU-{rng.randint(10000, 99999)}"
    action = rng.choice(CLEAN_ACTIONS)
    event_ts = base_time + timedelta(seconds=idx * 17)

    return {
        "idempotency_key": f"evt-{site.lower()}-{idx:06d}",
        "device_id": device,
        "site_code": site,
        "raw_notes": f"{action} {rng.randint(1, 18)}. Operator: {fake.first_name()}.",
        "payload": {
            "sku": sku,
            "quantity": rng.randint(1, 250),
            "unit_cost_usd": round(rng.uniform(4.5, 420.0), 2),
            "captured_at": event_ts.isoformat(),
            "offline_queued": False,
        },
    }


def _build_messy_event(
    idx: int,
    rng: random.Random,
    fake: Faker,
    base_time: datetime,
) -> dict[str, Any]:
    """Create a valid event with messy unstructured notes containing SKUs, currency, and PII."""
    site = rng.choice(SITE_CODES)
    device = f"{rng.choice(DEVICE_MODELS)}-{rng.randint(1, 30):02d}"
    sku_primary = f"SKU-{rng.randint(10000, 99999)}"
    sku_secondary = f"SKU-{rng.randint(10000, 99999)}"
    keyword = rng.choice(ESCALATION_KEYWORDS)
    amount_usd = f"${rng.uniform(250.0, 9800.0):,.2f}"
    phone = fake.numerify("+91-98########")
    email = f"{fake.user_name()}.{rng.randint(10, 99)}@fieldops-example.com"
    event_ts = base_time + timedelta(seconds=idx * 19)

    raw_notes = (
        f"[{keyword}] Damaged pallet on {sku_primary} & {sku_secondary}; "
        f"estimated loss {amount_usd}. Call supervisor {phone} or email {email} ASAP!"
    )

    return {
        "idempotency_key": f"evt-messy-{site.lower()}-{idx:06d}",
        "device_id": device,
        "site_code": site,
        "raw_notes": raw_notes,
        "payload": {
            "sku": sku_primary,
            "quantity": rng.randint(1, 120),
            "estimated_loss_usd": amount_usd,
            "captured_at": event_ts.isoformat(),
            "offline_queued": True,
        },
    }


def _build_corrupted_event(
    idx: int,
    rng: random.Random,
    base_time: datetime,
) -> dict[str, Any]:
    """Create a schema-drifted or malformed legacy ERP payload for quarantine."""
    site = rng.choice(SITE_CODES)
    legacy_ts = (base_time + timedelta(minutes=idx)).strftime("%m/%d/%Y %I:%M:%S %p")
    variant = idx % 4

    if variant == 0:
        return {
            "idempotency_key": f"evt-corrupt-{idx:06d}",
            "device_id": f"legacy-handheld-{rng.randint(1, 9):02d}",
            "raw_notes": "Legacy ERP export missing site_code with negative stock delta.",
            "payload": {
                "sku": f"OLD-{rng.randint(100, 999)}",
                "quantity": -rng.randint(1, 50),
                "legacy_timestamp": legacy_ts,
            },
        }
    if variant == 1:
        return {
            "idempotency_key": "",
            "device_id": f"legacy-erp-bridge-{rng.randint(1, 5):02d}",
            "site_code": site,
            "raw_notes": "Empty idempotency key from unpatched firmware.",
            "payload": {
                "quantity": -rng.randint(2, 20),
                "legacy_timestamp": legacy_ts,
            },
        }
    if variant == 2:
        return {
            "idempotency_key": f"evt-corrupt-{idx:06d}",
            "device_id": f"as400-connector-{rng.randint(1, 4):02d}",
            "site_code": site,
            "raw_notes": "Pipe-delimited legacy payload drift.",
            "payload": f"ERP_ERR|QTY=-{rng.randint(1, 15)}|TS={legacy_ts}",
        }
    return {
        "idempotency_key": f"evt-corrupt-{idx:06d}",
        "site_code": site,
        "raw_notes": "Corrupted batch import missing device_id.",
        "payload": {
            "quantity": -1,
            "legacy_timestamp": legacy_ts,
        },
    }


def _generate_block(
    block_size: int,
    start_idx: int,
    rng: random.Random,
    fake: Faker,
    base_time: datetime,
) -> list[tuple[str, dict[str, Any]]]:
    """Generate one stratified block with 70% clean, 15% duplicate, 10% messy, 5% corrupted."""
    clean_count = int(block_size * 0.70)
    duplicate_count = int(block_size * 0.15)
    messy_count = int(block_size * 0.10)
    corrupted_count = block_size - clean_count - duplicate_count - messy_count

    base_records: list[tuple[str, dict[str, Any]]] = []
    cursor = start_idx

    for _ in range(clean_count):
        base_records.append(("clean", _build_clean_event(cursor, rng, fake, base_time)))
        cursor += 1

    for _ in range(messy_count):
        base_records.append(("messy", _build_messy_event(cursor, rng, fake, base_time)))
        cursor += 1

    for _ in range(corrupted_count):
        base_records.append(("corrupted", _build_corrupted_event(cursor, rng, base_time)))
        cursor += 1

    rng.shuffle(base_records)

    seen_valid: list[dict[str, Any]] = []
    block_records: list[tuple[str, dict[str, Any]]] = []
    duplicates_remaining = duplicate_count
    slots_remaining = len(base_records)

    for category, record in base_records:
        block_records.append((category, record))
        slots_remaining -= 1
        if category in ("clean", "messy"):
            seen_valid.append(record)

        if duplicates_remaining > 0 and seen_valid:
            prob = duplicates_remaining / max(slots_remaining, 1)
            if slots_remaining == 0 or rng.random() < prob:
                emit_now = duplicates_remaining if slots_remaining == 0 else 1
                for _ in range(emit_now):
                    replay = dict(rng.choice(seen_valid))
                    block_records.append(("duplicate", replay))
                    duplicates_remaining -= 1

    return block_records


def generate_dataset(count: int, seed: int = 42) -> list[tuple[str, dict[str, Any]]]:
    """Generate a stratified dirty enterprise dataset of `count` events."""
    rng = random.Random(seed)  # noqa: S311
    fake = Faker()
    Faker.seed(seed)
    base_time = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)

    dataset: list[tuple[str, dict[str, Any]]] = []
    block_size = 1000
    remaining = count
    cursor = 0

    while remaining > 0:
        current_size = min(block_size, remaining)
        dataset.extend(_generate_block(current_size, cursor, rng, fake, base_time))
        cursor += current_size
        remaining -= current_size

    return dataset


def write_jsonl(records: list[tuple[str, dict[str, Any]]], output_path: Path) -> None:
    """Persist generated records as JSON Lines."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for _, record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_benchmark(
    records: list[tuple[str, dict[str, Any]]],
    database_url: str | None = None,
) -> BenchmarkReport:
    """Replay a batch in-process against FastAPI /ingest and compute exact DB metrics."""
    app_logger = logging.getLogger("field_ops_sync_copilot")
    previous_level = app_logger.level
    app_logger.setLevel(logging.ERROR)

    ingested_count = 0
    expected_duplicates = 0
    caught_duplicates = 0
    expected_corrupted = 0
    quarantined_corrupted = 0
    unexpected_responses = 0

    with tempfile.TemporaryDirectory() as tmp_dir:
        resolved_url = database_url or f"sqlite:///{Path(tmp_dir) / 'benchmark.db'}"
        bench_engine = create_sqlalchemy_engine(resolved_url)
        bench_session_local = sessionmaker(
            bind=bench_engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        init_db(bind_engine=bench_engine)

        def override_get_db() -> Generator[Session, None, None]:
            session = bench_session_local()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_get_db

        try:
            with TestClient(app) as client:
                start = time.perf_counter()
                for category, record in records:
                    if category == "duplicate":
                        expected_duplicates += 1
                    elif category == "corrupted":
                        expected_corrupted += 1

                    response = client.post("/ingest", json=record)
                    if response.status_code == 200:
                        status = response.json()["status"]
                        if status == "ingested":
                            ingested_count += 1
                        elif status == "duplicate_ignored" and category == "duplicate":
                            caught_duplicates += 1
                    elif response.status_code == 202:
                        body = response.json()
                        if body.get("status") == "quarantined" and category == "corrupted":
                            quarantined_corrupted += 1
                    else:
                        unexpected_responses += 1
                elapsed = time.perf_counter() - start
        finally:
            app.dependency_overrides.pop(get_db, None)
            bench_engine.dispose()
            app_logger.setLevel(previous_level)

    throughput = len(records) / elapsed if elapsed > 0 else 0.0
    return BenchmarkReport(
        total_events=len(records),
        ingested_count=ingested_count,
        expected_duplicates=expected_duplicates,
        caught_duplicates=caught_duplicates,
        expected_corrupted=expected_corrupted,
        quarantined_corrupted=quarantined_corrupted,
        unexpected_responses=unexpected_responses,
        elapsed_seconds=elapsed,
        throughput_eps=throughput,
    )


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for dataset generation and benchmarking."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate synthetic dirty field-ops & legacy ERP events "
            "and optionally benchmark /ingest."
        )
    )
    parser.add_argument(
        "--count",
        type=int,
        default=10000,
        help="Total number of events to generate (default: 10000).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "enterprise_events_10k.jsonl",
        help="Output JSONL path (default: data/enterprise_events_10k.jsonl).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Deterministic random seed (default: 42).",
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Replay a 1,000-event stratified batch against FastAPI /ingest and print metrics.",
    )
    parser.add_argument(
        "--benchmark-size",
        type=int,
        default=1000,
        help="Number of events to replay in benchmark mode (default: 1000).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="Optional SQLAlchemy database URL for benchmark replay (defaults to temp SQLite).",
    )
    return parser.parse_args()


def main() -> None:
    """Generate the enterprise dataset and run optional in-process benchmark."""
    args = parse_args()
    records = generate_dataset(count=args.count, seed=args.seed)
    write_jsonl(records, args.output)

    counts: dict[str, int] = {"clean": 0, "duplicate": 0, "messy": 0, "corrupted": 0}
    for category, _ in records:
        counts[category] = counts.get(category, 0) + 1

    print(
        f"Generated {len(records)} events -> {args.output} "
        f"(clean={counts['clean']}, duplicate={counts['duplicate']}, "
        f"messy={counts['messy']}, corrupted={counts['corrupted']})"
    )

    if args.benchmark:
        batch = records[: min(args.benchmark_size, len(records))]
        report = run_benchmark(batch, database_url=args.database_url)
        print("\n=== In-Process DB + Quarantine Benchmark (1,000-Event Stratified Batch) ===")
        print(f"Batch Size:               {report.total_events} events")
        print(f"Elapsed Time:             {report.elapsed_seconds:.4f} s")
        print(f"Throughput:               {report.throughput_eps:.2f} events/sec")
        print(f"200 Ingested (New):       {report.ingested_count}")
        print(
            f"200 Duplicate Ignored:    {report.caught_duplicates}/{report.expected_duplicates} "
            f"({report.duplicate_catch_rate:.2f}%)"
        )
        print(
            f"202 Quarantined (Drift):  {report.quarantined_corrupted}/{report.expected_corrupted} "
            f"({report.quarantine_catch_rate:.2f}%)"
        )
        if report.unexpected_responses:
            print(f"Unexpected Responses:     {report.unexpected_responses}")


if __name__ == "__main__":
    main()
