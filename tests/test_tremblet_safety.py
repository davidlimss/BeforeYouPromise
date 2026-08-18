from __future__ import annotations

import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ai.training import tremblet_benchmark as benchmark
from ai.training import tremblet_safety as safety

SUMMARY_PATH = Path("evaluation/tremblet_safety_summary.json")
RESULTS_PATH = Path("evaluation/tremblet_safety_calibration_results.csv")
DIAGNOSTICS_PATH = Path("evaluation/tremblet_safety_diagnostics.csv")


def test_one_sided_residual_formula_is_actual_minus_prediction() -> None:
    actual = np.array([10.0, 20.0, 30.0])
    prediction = np.array([12.0, 18.0, 35.0])

    one_sided = safety.conformity_scores(
        actual, prediction, "signed_underprediction_residual"
    )
    symmetric = safety.conformity_scores(actual, prediction, "absolute_residual")

    assert one_sided.tolist() == [-2.0, 2.0, -5.0]
    assert symmetric.tolist() == [2.0, 2.0, 5.0]


def test_finite_sample_quantile_is_deterministic_and_uses_ceil_rank() -> None:
    scores = [9.0, 2.0, 7.0, 1.0, 4.0, 8.0, 3.0, 6.0, 5.0]

    first = safety.finite_sample_quantile(scores, 0.80)
    repeated = safety.finite_sample_quantile(list(reversed(scores)), 0.80)

    assert first == repeated == (8.0, 8)


def test_upper_safety_metrics_cover_miss_magnitude_and_native_width() -> None:
    actual = np.array([10.0, 20.0, 30.0, 40.0])
    prediction = np.array([9.0, 18.0, 29.0, 34.0])
    upper = np.array([10.0, 19.0, 31.0, 35.0])

    metrics = safety.upper_safety_metrics(actual, prediction, upper)

    assert metrics["upper_coverage_rate"] == pytest.approx(0.5)
    assert metrics["miss_rate"] == pytest.approx(0.5)
    assert metrics["miss_count"] == 2
    assert metrics["mean_miss_magnitude_native_unit"] == pytest.approx(3.0)
    assert metrics["p95_miss_magnitude_native_unit"] == pytest.approx(4.8)
    assert metrics["mean_upper_margin_native_unit"] == pytest.approx(1.25)
    assert metrics["normalized_upper_bound_width"] == pytest.approx(0.05)


def test_calibration_crossfit_is_deterministic() -> None:
    actual = np.linspace(100.0, 140.0, 30)
    prediction = actual + np.sin(np.arange(30)) * 4
    method = next(
        item
        for item in safety.safety_methods()
        if item.method_id == "one_sided_upper_95"
    )

    first_upper, first_folds = safety.crossfit_upper_bounds(
        actual, prediction, method, random_seed=42
    )
    repeated_upper, repeated_folds = safety.crossfit_upper_bounds(
        actual, prediction, method, random_seed=42
    )

    assert np.array_equal(first_upper, repeated_upper)
    assert first_folds == repeated_folds
    assert sum(item["diagnostic_rows"] for item in first_folds) == len(actual)


def test_method_selection_does_not_use_old_final_test_metrics() -> None:
    rows = []
    for environment in ("a", "b"):
        for method in safety.safety_methods():
            rows.append(
                {
                    "environment_id": environment,
                    "method_id": method.method_id,
                    "old_final_test_coverage": (
                        0.0 if method.method_id == safety.SELECTED_METHOD_ID else 1.0
                    ),
                }
            )

    selected, reason = safety.select_safety_method(rows, expected_environment_count=2)

    assert selected == "one_sided_upper_95"
    assert "asymmetric cost" in reason
    assert "old_final_test" not in inspect.getsource(safety.select_safety_method)


def test_completed_outputs_preserve_calibration_test_separation_and_native_unit() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    results = pd.read_csv(RESULTS_PATH)
    diagnostics = pd.read_csv(DIAGNOSTICS_PATH)

    assert len(results) == 27
    assert set(results["method_id"]) == {
        method.method_id for method in safety.safety_methods()
    }
    assert set(results["target_unit"]) == {benchmark.TARGET_UNIT}
    assert set(results["evidence_role"]) == {safety.EVIDENCE_ROLE}
    assert set(diagnostics["evidence_role"]) == {safety.EVIDENCE_ROLE}
    assert summary["target_unit"] == "native_fjsp_time_unit"
    assert summary["calibration_protocol"]["train_labels_accessed"] is False
    assert summary["calibration_protocol"]["old_final_test_features_accessed"] is False
    assert summary["calibration_protocol"]["old_final_test_labels_accessed"] is False
    assert summary["calibration_protocol"]["old_final_test_use"] == "NONE"
    assert (
        summary["calibration_protocol"]["old_final_test_status"]
        == "EXPOSED_HISTORICAL_TEST"
    )
    assert not any("test" in column.lower() for column in results.columns)


def test_completed_artifacts_reproduce_symmetric_radius_without_replacing_models() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    results = pd.read_csv(RESULTS_PATH)
    symmetric = results[results["method_id"] == "existing_symmetric_upper_90"]

    assert symmetric["stored_phase6b_radius_matches"].all()
    assert summary["frozen_phase6b_artifacts_unchanged"] is True
    assert summary["protected_phase6b_evaluation_files_unchanged"] is True
    assert summary["runtime_artifacts_unchanged"] is True
    for environment, hashes in summary[
        "frozen_primary_model_hashes_before_start"
    ].items():
        model = safety.PHASE6B_ARTIFACT_ROOT / environment / "model.joblib"
        preprocessing = (
            safety.PHASE6B_ARTIFACT_ROOT / environment / "preprocessing.joblib"
        )
        assert safety.file_sha256(model) == hashes["model_sha256"]
        assert (
            safety.file_sha256(preprocessing) == hashes["preprocessing_sha256"]
        )


def test_completed_phase_is_offline_only_and_not_confirmatory() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))

    assert summary["offline_only"] is True
    assert summary["fresh_evidence"]["status"] == (
        "NO_FRESH_CONFIRMATORY_HOLDOUT_AVAILABLE"
    )
    assert summary["fresh_evidence"]["fresh_test_file_created"] is False
    assert summary["confirmatory_evaluation"] is None
    assert summary["safety_gate"]["gate_pass"] is False
    assert summary["final_decision"] == "METHOD_PROMISING_BUT_NOT_CONFIRMATORY"
    assert summary["authorized_for_runtime_promise"] is False
    assert summary["runtime_integration_performed"] is False
    assert not safety.FRESH_TEST_PATH.exists()
    source = inspect.getsource(safety)
    assert "requests" not in source
    assert "Invoke-WebRequest" not in source
