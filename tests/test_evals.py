"""Tests verifying the 50-example golden dataset passes all CI quality gates."""

from pathlib import Path

from evals.run_evals import (
    GATE_CATEGORY_ACCURACY,
    GATE_GROUNDING_RATE,
    GATE_PII_RECALL,
    GATE_SKU_F1,
    GATE_URGENCY_ACCURACY,
    run_evaluation,
)


def test_golden_dataset_passes_all_quality_gates() -> None:
    """All 50 golden examples satisfy PII, category, urgency, SKU F1, and grounding gates."""
    dataset_path = Path(__file__).resolve().parent.parent / "evals" / "golden_dataset.jsonl"
    report = run_evaluation(dataset_path)

    assert report.dataset_size == 50
    assert report.pii_recall >= GATE_PII_RECALL
    assert report.category_accuracy >= GATE_CATEGORY_ACCURACY
    assert report.urgency_accuracy >= GATE_URGENCY_ACCURACY
    assert report.sku_f1 >= GATE_SKU_F1
    assert report.grounding_rate >= GATE_GROUNDING_RATE
    assert report.gates_passed is True
