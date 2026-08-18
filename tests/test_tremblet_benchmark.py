from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ai.training import tremblet_benchmark as benchmark

PROFILE = Path("data/external/tremblet_makespan/qualification_profile.json")
SUMMARY = Path("evaluation/tremblet_benchmark_summary.json")
ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet")
SPLIT_ROOT = Path("evaluation/splits")


def test_split_is_deterministic_complete_and_isolated() -> None:
    sample_ids = tuple(f"sample-{index}" for index in range(101))

    first = benchmark.create_split_manifest(sample_ids, "environment-a", 42)
    repeated = benchmark.create_split_manifest(sample_ids, "environment-a", 42)
    different = benchmark.create_split_manifest(sample_ids, "environment-a", 43)

    assert first == repeated
    assert first != different
    assert len(first.train_indices) == 70
    assert len(first.calibration_indices) == 15
    assert len(first.test_indices) == 16
    assert set(first.train_indices).isdisjoint(first.calibration_indices)
    assert set(first.train_indices).isdisjoint(first.test_indices)
    assert set(first.calibration_indices).isdisjoint(first.test_indices)
    assert set(first.train_indices) | set(first.calibration_indices) | set(
        first.test_indices
    ) == set(range(101))


def test_qualified_environments_remain_separate_and_target_is_not_a_feature() -> None:
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))

    environments = benchmark.environment_manifest(profile)
    primary = [
        item
        for item in environments
        if item["benchmark_role"] == benchmark.PRIMARY_ROLE
    ]
    supplementary = [
        item
        for item in environments
        if item["benchmark_role"] == benchmark.SUPPLEMENTARY_ROLE
    ]

    assert len(environments) == 22
    assert len(primary) == 9
    assert len(supplementary) == 13
    assert len({item["environment_id"] for item in environments}) == 22
    assert {item["feature_count"] for item in environments} == {6, 10, 15, 20}
    assert all(
        benchmark.TARGET_COLUMN not in item["feature_columns"] for item in environments
    )
    assert all(item["target_unit"] == "native_fjsp_time_unit" for item in environments)


def test_candidate_grid_contains_every_required_family_without_xgboost() -> None:
    families = {spec.model_family for spec in benchmark.candidate_specs()}

    assert families == {
        "train_mean",
        "train_median",
        "ridge",
        "random_forest",
        "extra_trees",
        "hist_gradient_boosting",
    }


def test_metric_and_conformal_formulas() -> None:
    actual = np.array([10.0, 20.0, 30.0, 40.0])
    predicted = np.array([8.0, 22.0, 29.0, 45.0])

    metrics = benchmark.regression_metrics(actual, predicted)
    radius, rank = benchmark.finite_sample_radius([1, 2, 3, 4, 5, 6, 7, 8, 9], 0.80)
    interval = benchmark.interval_metrics(
        actual, predicted, radius=5.0, nominal_coverage=0.90
    )

    assert metrics["mae"] == pytest.approx(2.5)
    assert metrics["rmse"] == pytest.approx(np.sqrt(8.5))
    assert metrics["nmae"] == pytest.approx(0.1)
    assert metrics["under_prediction_rate"] == pytest.approx(0.5)
    assert metrics["mean_under_prediction_magnitude"] == pytest.approx(1.5)
    assert radius == 8.0
    assert rank == 8
    assert interval["empirical_coverage"] == 1.0
    assert interval["conservative_coverage_rate"] == 1.0
    assert interval["normalized_interval_width"] == pytest.approx(0.4)


def test_environment_artifacts_preserve_partition_roles_and_authorization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rng = np.random.default_rng(7)
    features = rng.uniform(1, 5, size=(140, 3))
    frame = pd.DataFrame(
        features,
        columns=[f"Lot size for product {index}" for index in range(3)],
    )
    frame[benchmark.TARGET_COLUMN] = (
        10 + 4 * features[:, 0] + 2 * features[:, 1] ** 2 + features[:, 2]
    )
    raw = frame.to_csv(index=False).encode("utf-8")
    manifest = {
        "environment_id": "setupless_synthetic_lot_1_5",
        "source_file": "synthetic.csv",
        "source_file_sha256": sha256(raw).hexdigest(),
        "benchmark_role": benchmark.SUPPLEMENTARY_ROLE,
        "benchmark_instance": "synthetic",
        "benchmark_family": "test",
        "setup_regime": "without_sequence_dependent_setup",
        "lot_size_support": [1, 5],
        "row_count": len(frame),
        "feature_count": 3,
        "feature_columns": [f"Lot size for product {index}" for index in range(3)],
        "target_column": benchmark.TARGET_COLUMN,
        "target_name": benchmark.TARGET_NAME,
        "target_unit": benchmark.TARGET_UNIT,
        "authorization_status": benchmark.AUTHORIZATION_STATUS,
    }
    bounded_specs = (
        benchmark.CandidateSpec("train_mean", "train_mean", {}, 0),
        benchmark.CandidateSpec("train_median", "train_median", {}, 1),
        benchmark.CandidateSpec("ridge_alpha_1", "ridge", {"alpha": 1.0}, 2),
    )
    monkeypatch.setattr(benchmark, "candidate_specs", lambda: bounded_specs)

    result, validation, errors = benchmark.evaluate_environment(
        raw,
        manifest,
        global_seed=42,
        artifact_root=tmp_path / "artifacts",
        split_root=tmp_path / "splits",
    )

    artifact_directory = tmp_path / "artifacts" / manifest["environment_id"]
    assert {path.name for path in artifact_directory.iterdir()} == {
        "model.joblib",
        "preprocessing.joblib",
        "conformal.json",
        "metadata.json",
    }
    metadata = json.loads(
        (artifact_directory / "metadata.json").read_text(encoding="utf-8")
    )
    conformal = json.loads(
        (artifact_directory / "conformal.json").read_text(encoding="utf-8")
    )
    split = json.loads(
        (tmp_path / "splits" / f"{manifest['environment_id']}.json").read_text(
            encoding="utf-8"
        )
    )

    assert result["train_rows"] == 98
    assert result["calibration_rows"] == 21
    assert result["test_rows"] == 21
    assert len(validation) == 3
    assert len(errors) == 21
    assert metadata["target_excluded_from_features"] is True
    assert metadata["target_unit"] == "native_fjsp_time_unit"
    assert metadata["authorization_status"] == "OFFLINE_BENCHMARK_ONLY"
    assert metadata["authorized_for_runtime_promise"] is False
    assert metadata["runtime_integration_performed"] is False
    assert metadata["preprocessing_fit_partition"] == "TRAIN only"
    assert metadata["data_usage"]["conformal_residual_calibration"] == (
        "CALIBRATION only"
    )
    assert metadata["data_usage"]["final_metrics"].startswith("FINAL TEST only")
    assert (
        conformal["calibration_sample_id_sha256"]
        == metadata["data_usage"]["calibration_sample_id_sha256"]
    )
    assert (
        conformal["calibration_sample_id_sha256"]
        != metadata["data_usage"]["test_sample_id_sha256"]
    )
    assert set(split["calibration_indices"]).isdisjoint(split["test_indices"])


def test_reader_rejects_target_in_feature_schema() -> None:
    frame = pd.DataFrame({"Lot size for product 0": [1.0], "Objective value": [2.0]})
    raw = frame.to_csv(index=False).encode("utf-8")
    manifest = {
        "source_file": "invalid.csv",
        "source_file_sha256": sha256(raw).hexdigest(),
        "feature_columns": ["Lot size for product 0", "Objective value"],
        "row_count": 1,
    }

    with pytest.raises(ValueError, match="target must never appear"):
        benchmark._read_environment(raw, manifest)


def test_completed_benchmark_outputs_keep_primary_and_supplementary_separate() -> None:
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    primary = pd.read_csv("evaluation/tremblet_primary_results.csv")
    supplementary = pd.read_csv("evaluation/tremblet_supplementary_results.csv")

    assert len(primary) == 9
    assert len(supplementary) == 13
    assert set(primary["benchmark_role"]) == {benchmark.PRIMARY_ROLE}
    assert set(supplementary["benchmark_role"]) == {benchmark.SUPPLEMENTARY_ROLE}
    assert set(primary["environment_id"]).isdisjoint(supplementary["environment_id"])
    assert summary["experimental_regime"] == "IN_INSTANCE_GENERALIZATION"
    assert summary["target_name"] == "solver_found_plan_makespan"
    assert summary["target_unit"] == "native_fjsp_time_unit"
    assert summary["authorization_status"] == "OFFLINE_BENCHMARK_ONLY"
    assert summary["authorized_for_runtime_promise"] is False
    assert summary["runtime_integration_performed"] is False
    if "reporting_refresh" in summary:
        assert summary["reporting_refresh"]["final_test_repredicted"] is False
    assert (
        summary["primary"]["family_validation"]["most_consistent_nonbaseline_family"]
        == "hist_gradient_boosting"
    )
    assert summary["architecture_adaptation"]["decision"] == "DO_NOT_PROCEED"


def test_completed_artifact_metadata_and_split_roles() -> None:
    environment_directories = sorted(
        path for path in ARTIFACT_ROOT.iterdir() if path.is_dir()
    )
    split_paths = sorted(SPLIT_ROOT.glob("*.json"))

    assert len(environment_directories) == 22
    assert len(split_paths) == 22
    for directory in environment_directories:
        assert {path.name for path in directory.iterdir()} == {
            "model.joblib",
            "preprocessing.joblib",
            "conformal.json",
            "metadata.json",
        }
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        conformal = json.loads(
            (directory / "conformal.json").read_text(encoding="utf-8")
        )
        split = json.loads(
            (SPLIT_ROOT / f"{metadata['environment_id']}.json").read_text(
                encoding="utf-8"
            )
        )
        train_ids = set(split["train_sample_ids"])
        calibration_ids = set(split["calibration_sample_ids"])
        test_ids = set(split["test_sample_ids"])

        assert train_ids.isdisjoint(calibration_ids)
        assert train_ids.isdisjoint(test_ids)
        assert calibration_ids.isdisjoint(test_ids)
        assert metadata["data_usage"]["model_and_hyperparameter_selection"].startswith(
            "TRAIN-only"
        )
        assert metadata["data_usage"]["conformal_residual_calibration"] == (
            "CALIBRATION only"
        )
        assert metadata["data_usage"]["final_metrics"].startswith("FINAL TEST only")
        assert metadata["target_excluded_from_features"] is True
        assert metadata["target_unit"] == "native_fjsp_time_unit"
        assert metadata["authorization_status"] == "OFFLINE_BENCHMARK_ONLY"
        assert metadata["authorized_for_runtime_promise"] is False
        if "reporting_refresh" in metadata:
            assert metadata["reporting_refresh"]["final_test_repredicted"] is False
        assert (
            conformal["calibration_sample_id_sha256"]
            == metadata["data_usage"]["calibration_sample_id_sha256"]
        )
        assert (
            conformal["calibration_sample_id_sha256"]
            != metadata["data_usage"]["test_sample_id_sha256"]
        )
