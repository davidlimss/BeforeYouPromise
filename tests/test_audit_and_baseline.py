from __future__ import annotations

from pathlib import Path

from ai.audit import audit_operational_data
from ai.preprocessing.ingestion import read_operational_file
from ai.training.baseline import ProcessingTimeBaseline, evaluate_baselines


def _demo_frame():
    source = Path("data/demo/production_jobs.csv")
    return read_operational_file(source.name, source.read_bytes()).frame


def test_data_audit_covers_required_quality_checks() -> None:
    frame = _demo_frame()

    audit = audit_operational_data(
        frame,
        source="data/demo/production_jobs.csv",
        data_classification="SIMULATED_DEMO",
    )

    assert audit.shape == {"rows": 11, "columns": 10}
    assert audit.duplicate_rows == 0
    assert audit.impossible_values["quantity_non_positive"] == 0
    assert audit.target_distribution["scope"] == "completed_jobs"
    assert audit.target_distribution["count"] == 8
    assert audit.categorical_cardinality["workcenter"] == 2
    assert audit.temporal_leakage_assessment


def test_product_family_median_baseline() -> None:
    completed = _demo_frame().query("status == 'completed'")
    model = ProcessingTimeBaseline().fit(completed)

    prediction = model.predict("A")

    assert prediction.processing_time_hours == 11.5
    assert prediction.comparable_jobs == 4
    assert prediction.used_global_fallback is False


def test_baseline_evaluation_uses_temporal_holdout() -> None:
    completed = _demo_frame().query("status == 'completed'")

    report = evaluate_baselines(completed)

    assert report["split_strategy"] == "chronological_by_release_date"
    assert report["train_rows"] == 6
    assert report["test_rows"] == 2
    assert set(report["results"]) == {
        "global_mean",
        "global_median",
        "product_family_mean",
        "product_family_median",
    }
