from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.features.processing_time import FEATURE_COLUMNS, TARGET_COLUMN, analyze_leakage
from ai.inference.processing_time import ProcessingTimePredictor
from ai.preprocessing.ingestion import read_operational_file
from ai.training.model_comparison import (
    ComparisonConfig,
    candidate_estimators,
    run_model_comparison,
    temporal_holdout_split,
)

HISTORY = Path("data/demo/historical_processing_times.csv")


def _history_frame():
    return read_operational_file(HISTORY.name, HISTORY.read_bytes()).frame


def test_leakage_analysis_blocks_target_and_temporal_fields() -> None:
    frame = _history_frame()

    report = analyze_leakage(frame)

    assert report.passed is True
    assert TARGET_COLUMN not in FEATURE_COLUMNS
    assert set(FEATURE_COLUMNS) == {"quantity", "product_family", "workcenter"}
    assert report.excluded_columns["release_date"].startswith("Temporal split key")
    assert ["product_family", "setup_family"] in report.duplicate_feature_pairs
    assert {"status", "priority"}.issubset(report.constant_columns)


def test_temporal_split_keeps_holdout_strictly_after_training() -> None:
    ordered, split = temporal_holdout_split(_history_frame(), ComparisonConfig())

    assert len(split.train_indices) == 6
    assert len(split.holdout_indices) == 2
    assert split.train_max_date == "2026-07-22"
    assert split.holdout_min_date == "2026-07-29"
    assert set(split.train_order_ids).isdisjoint(split.holdout_order_ids)
    assert ordered.loc[list(split.train_indices), "release_date"].max() < ordered.loc[
        list(split.holdout_indices), "release_date"
    ].min()


def test_all_required_candidates_are_declared_before_evaluation() -> None:
    assert set(candidate_estimators(42)) == {
        "global_mean",
        "global_median",
        "linear_regression",
        "ridge",
        "random_forest",
        "hist_gradient_boosting",
    }


def test_comparison_persists_complete_artifact_set_and_supports_inference(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"

    summary = run_model_comparison(HISTORY, artifacts)

    assert len(summary.results) == 6
    assert summary.selected_model in {row["model"] for row in summary.results}
    expected_files = {
        "model_comparison.csv",
        "best_model.joblib",
        "preprocessing.joblib",
        "inference_pipeline.joblib",
        "feature_schema.json",
        "leakage_analysis.json",
        "reproducibility_metadata.json",
    }
    assert {path.name for path in artifacts.iterdir()} == expected_files
    metadata = json.loads(
        (artifacts / "reproducibility_metadata.json").read_text(encoding="utf-8")
    )
    assert metadata["selected_model"] == summary.selected_model
    assert metadata["optional_candidates"]["xgboost"]["included"] is False
    assert metadata["optional_candidates"]["catboost"]["included"] is False

    prediction = ProcessingTimePredictor(artifacts).predict(
        quantity=480,
        product_family="A",
        workcenter="M1",
    )
    assert prediction.predicted_processing_time > 0
    assert prediction.selected_model == summary.selected_model
    assert prediction.warnings


def test_current_state_dataset_is_not_eligible_for_training(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="completed jobs"):
        run_model_comparison(
            Path("data/demo/production_jobs.csv"),
            tmp_path / "artifacts",
        )
