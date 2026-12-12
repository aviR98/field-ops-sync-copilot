"""Golden-dataset evaluation harness and CI quality gates for Archify / Field Ops Copilot."""

import argparse
import json
import math
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.extractor import extract_work_order  # noqa: E402
from app.services.pii_redactor import redact_pii  # noqa: E402

GATE_PII_RECALL = 0.98
GATE_CATEGORY_ACCURACY = 0.90
GATE_URGENCY_ACCURACY = 0.90
GATE_SKU_F1 = 0.90
GATE_GROUNDING_RATE = 0.95


@dataclass(frozen=True)
class EvalReport:
    """Quantitative evaluation metrics and CI gate results."""

    dataset_size: int
    pii_recall: float
    category_accuracy: float
    urgency_accuracy: float
    sku_f1: float
    grounding_rate: float
    hitl_routing_accuracy: float
    p95_latency_ms: float
    gates_passed: bool
    failures: list[dict[str, Any]]


def _percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile for non-empty latency samples."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def run_evaluation(dataset_path: Path) -> EvalReport:
    """Evaluate PII redactor and grounded extractor across the golden dataset."""
    rows = [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    total_pii = 0
    scrubbed_pii = 0
    category_correct = 0
    urgency_correct = 0
    hitl_correct = 0

    sku_tp = 0
    sku_fp = 0
    sku_fn = 0

    total_spans = 0
    grounded_spans = 0

    latencies_ms: list[float] = []
    failures: list[dict[str, Any]] = []

    for item in rows:
        raw_notes: str = item["raw_notes"]
        payload: dict[str, Any] = item.get("payload", {})

        start = time.perf_counter()
        redaction = redact_pii(raw_notes)
        work_order = extract_work_order(redaction.redacted_text, payload=payload)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        latencies_ms.append(elapsed_ms)

        # 1. PII recall
        for pii_entity in item.get("injected_pii", []):
            total_pii += 1
            if pii_entity not in redaction.redacted_text:
                scrubbed_pii += 1
            else:
                failures.append({"id": item["id"], "type": "pii_leak", "entity": pii_entity})

        # 2. Category & urgency accuracy
        if work_order.incident_category == item["expected_category"]:
            category_correct += 1
        else:
            failures.append(
                {
                    "id": item["id"],
                    "type": "category_mismatch",
                    "expected": item["expected_category"],
                    "actual": work_order.incident_category,
                }
            )

        if work_order.urgency == item["expected_urgency"]:
            urgency_correct += 1
        else:
            failures.append(
                {
                    "id": item["id"],
                    "type": "urgency_mismatch",
                    "expected": item["expected_urgency"],
                    "actual": work_order.urgency,
                }
            )

        if work_order.requires_human_review == item["expected_requires_human_review"]:
            hitl_correct += 1

        # 3. Micro SKU F1
        expected_skus = {s.upper() for s in item.get("expected_skus", [])}
        actual_skus = {s.upper() for s in work_order.sku_codes}
        sku_tp += len(expected_skus & actual_skus)
        sku_fp += len(actual_skus - expected_skus)
        sku_fn += len(expected_skus - actual_skus)

        # 4. Grounding rate
        for span in work_order.evidence_spans:
            total_spans += 1
            if span and span in redaction.redacted_text:
                grounded_spans += 1
            else:
                failures.append({"id": item["id"], "type": "ungrounded_span", "span": span})

    n = max(len(rows), 1)
    pii_recall = scrubbed_pii / total_pii if total_pii else 1.0
    category_accuracy = category_correct / n
    urgency_accuracy = urgency_correct / n
    hitl_routing_accuracy = hitl_correct / n

    precision = sku_tp / (sku_tp + sku_fp) if (sku_tp + sku_fp) else 1.0
    recall = sku_tp / (sku_tp + sku_fn) if (sku_tp + sku_fn) else 1.0
    sku_f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    grounding_rate = grounded_spans / total_spans if total_spans else 1.0
    p95_ms = _percentile(latencies_ms, 95.0)

    gates_passed = (
        pii_recall >= GATE_PII_RECALL
        and category_accuracy >= GATE_CATEGORY_ACCURACY
        and urgency_accuracy >= GATE_URGENCY_ACCURACY
        and sku_f1 >= GATE_SKU_F1
        and grounding_rate >= GATE_GROUNDING_RATE
    )

    return EvalReport(
        dataset_size=len(rows),
        pii_recall=round(pii_recall, 4),
        category_accuracy=round(category_accuracy, 4),
        urgency_accuracy=round(urgency_accuracy, 4),
        sku_f1=round(sku_f1, 4),
        grounding_rate=round(grounding_rate, 4),
        hitl_routing_accuracy=round(hitl_routing_accuracy, 4),
        p95_latency_ms=round(p95_ms, 4),
        gates_passed=gates_passed,
        failures=failures,
    )


def format_markdown_report(report: EvalReport) -> str:
    """Render evaluation metrics and CI quality gate pass/fail status as Markdown."""
    status_badge = "PASS" if report.gates_passed else "FAIL"
    lines = [
        f"# Golden-Dataset Evaluation Report ({status_badge})",
        "",
        f"- **Dataset Size:** {report.dataset_size} examples",
        f"- **P95 Extraction Latency:** {report.p95_latency_ms:.3f} ms",
        "",
        "| Metric | Score | Gate | Status |",
        "| --- | --- | --- | --- |",
        (
            f"| PII Recall | {report.pii_recall:.2%} | >= {GATE_PII_RECALL:.0%} | "
            f"{'PASS' if report.pii_recall >= GATE_PII_RECALL else 'FAIL'} |"
        ),
        (
            f"| Category Accuracy | {report.category_accuracy:.2%} | "
            f">= {GATE_CATEGORY_ACCURACY:.0%} | "
            f"{'PASS' if report.category_accuracy >= GATE_CATEGORY_ACCURACY else 'FAIL'} |"
        ),
        (
            f"| Urgency Accuracy | {report.urgency_accuracy:.2%} | "
            f">= {GATE_URGENCY_ACCURACY:.0%} | "
            f"{'PASS' if report.urgency_accuracy >= GATE_URGENCY_ACCURACY else 'FAIL'} |"
        ),
        (
            f"| SKU Extraction F1 | {report.sku_f1:.2%} | >= {GATE_SKU_F1:.0%} | "
            f"{'PASS' if report.sku_f1 >= GATE_SKU_F1 else 'FAIL'} |"
        ),
        (
            f"| Evidence Grounding Rate | {report.grounding_rate:.2%} | "
            f">= {GATE_GROUNDING_RATE:.0%} | "
            f"{'PASS' if report.grounding_rate >= GATE_GROUNDING_RATE else 'FAIL'} |"
        ),
        f"| HITL Routing Accuracy | {report.hitl_routing_accuracy:.2%} | info | INFO |",
    ]
    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    """Parse CLI options for golden-dataset evaluation."""
    parser = argparse.ArgumentParser(description="Run golden-dataset quality gate evaluations.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=PROJECT_ROOT / "evals" / "golden_dataset.jsonl",
        help="Path to golden JSONL dataset.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=PROJECT_ROOT / "evals" / "latest_eval_report.json",
        help="Path to write JSON evaluation report when --write-report is passed.",
    )
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="Write JSON and Markdown reports to --report (off by default to keep git clean).",
    )
    return parser.parse_args()


def main() -> None:
    """Run evals, optionally persist JSON + Markdown reports, and enforce CI quality gates."""
    args = parse_args()
    report = run_evaluation(args.dataset)
    markdown_summary = format_markdown_report(report)

    if args.write_report:
        payload = asdict(report)
        payload["markdown_summary"] = markdown_summary
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

        md_path = args.report.with_suffix(".md")
        md_path.write_text(markdown_summary, encoding="utf-8")

    print(markdown_summary)
    if not report.gates_passed:
        print(f"Quality gates FAILED ({len(report.failures)} issue(s)).", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
