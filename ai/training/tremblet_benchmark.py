"""Offline per-environment benchmark for solver-found plan makespan estimation."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import io
import json
import platform
import re
import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import ceil, sqrt
from pathlib import Path
from time import perf_counter, perf_counter_ns
from typing import Any
from zipfile import ZipFile

import joblib
import numpy as np
import pandas as pd
from sklearn.base import RegressorMixin
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import (
    ExtraTreesRegressor,
    HistGradientBoostingRegressor,
    RandomForestRegressor,
)
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold
from sklearn.preprocessing import StandardScaler

SOURCE_ARCHIVE = Path(
    "data/raw/external/tremblet_makespan/zenodo_8081180/IJPR_lot-sizes_instance.zip"
)
QUALIFICATION_PROFILE = Path(
    "data/external/tremblet_makespan/qualification_profile.json"
)
ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet")
EVALUATION_ROOT = Path("evaluation")
REPORT_PATH = Path("docs/PHASE6B_MAKESPAN_BENCHMARK.md")

DATASET_DOI = "10.5281/zenodo.8081180"
TARGET_COLUMN = "Objective value"
TARGET_NAME = "solver_found_plan_makespan"
TARGET_UNIT = "native_fjsp_time_unit"
AUTHORIZATION_STATUS = "OFFLINE_BENCHMARK_ONLY"
PRIMARY_ROLE = "paper_aligned_primary_benchmark"
SUPPLEMENTARY_ROLE = "supplementary_robustness_benchmark"
NOMINAL_COVERAGES = (0.80, 0.90, 0.95)
PRIMARY_COVERAGE = 0.90
TRAIN_FRACTION = 0.70
CALIBRATION_FRACTION = 0.15
TEST_FRACTION = 0.15
SELECTION_CLOSE_RELATIVE_TOLERANCE = 0.005
CV_FOLDS = 3
LATENCY_WARMUP_RUNS = 20
LATENCY_MEASURED_RUNS = 300
MINIMUM_SUPPORT_GROUP_ROWS = 30
EXACT_COMMAND = (
    r".\.venv\Scripts\python.exe -m ai.training.tremblet_benchmark --seed 42"
)


@dataclass(frozen=True)
class CandidateSpec:
    candidate_id: str
    model_family: str
    hyperparameters: dict[str, Any]
    simplicity_order: int


@dataclass(frozen=True)
class SplitManifest:
    environment_id: str
    global_seed: int
    environment_seed: int
    strategy: str
    train_fraction: float
    calibration_fraction: float
    test_fraction: float
    train_indices: tuple[int, ...]
    calibration_indices: tuple[int, ...]
    test_indices: tuple[int, ...]
    train_sample_ids: tuple[str, ...]
    calibration_sample_ids: tuple[str, ...]
    test_sample_ids: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _hash_text(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _derived_seed(global_seed: int, namespace: str) -> int:
    digest = sha256(f"{global_seed}:{namespace}".encode()).digest()
    return int.from_bytes(digest[:4], byteorder="big", signed=False)


def _instance_sort_key(instance: str) -> tuple[str, int]:
    match = re.fullmatch(r"([a-z]+)(\d+)", instance)
    if match is None:
        return instance, 0
    return match.group(1), int(match.group(2))


def environment_id(table: dict[str, Any]) -> str:
    setup = (
        "setupless"
        if table["setup_regime"] == "without_sequence_dependent_setup"
        else "setup"
    )
    low, high = table["lot_size_support"]
    return f"{setup}_{table['benchmark_instance']}_lot_{low}_{high}"


def environment_manifest(profile: dict[str, Any]) -> list[dict[str, Any]]:
    if profile["qualification"]["ml_data_contract"] != (
        "QUALIFIED_WITH_SCOPE_LIMITATION"
    ):
        raise ValueError("Tremblet dataset has not passed the required data gate.")
    if profile["qualification"]["operational_promise_authorization"] != "DENY":
        raise ValueError("Qualification unexpectedly authorizes operational promises.")

    environments = []
    for filename, table in profile["tables"].items():
        if table["archive_role"] not in {PRIMARY_ROLE, SUPPLEMENTARY_ROLE}:
            raise ValueError(f"Unknown benchmark role for {filename}")
        environments.append(
            {
                "environment_id": environment_id(table),
                "source_file": filename,
                "source_file_sha256": table["sha256"],
                "benchmark_role": table["archive_role"],
                "benchmark_instance": table["benchmark_instance"],
                "benchmark_family": table["benchmark_family"],
                "setup_regime": table["setup_regime"],
                "lot_size_support": table["lot_size_support"],
                "row_count": table["row_count"],
                "feature_count": table["feature_count"],
                "feature_columns": table["feature_columns"],
                "target_column": table["target_column"],
                "target_name": TARGET_NAME,
                "target_unit": TARGET_UNIT,
                "authorization_status": AUTHORIZATION_STATUS,
            }
        )
    role_order = {PRIMARY_ROLE: 0, SUPPLEMENTARY_ROLE: 1}
    return sorted(
        environments,
        key=lambda item: (
            role_order[item["benchmark_role"]],
            _instance_sort_key(item["benchmark_instance"]),
            item["lot_size_support"],
            item["setup_regime"],
        ),
    )


def stable_sample_ids(features: pd.DataFrame, environment: str) -> tuple[str, ...]:
    identifiers = []
    for row in features.to_numpy(dtype=float):
        feature_key = "|".join(float(value).hex() for value in row)
        identifiers.append(_hash_text(f"{environment}|{feature_key}"))
    if len(set(identifiers)) != len(identifiers):
        raise ValueError(f"Duplicate feature vectors found in {environment}.")
    return tuple(identifiers)


def create_split_manifest(
    sample_ids: Sequence[str], environment: str, global_seed: int
) -> SplitManifest:
    row_count = len(sample_ids)
    if row_count < 20:
        raise ValueError("At least 20 rows are required for the three-way split.")
    if len(set(sample_ids)) != row_count:
        raise ValueError("Sample IDs must be unique before splitting.")

    train_rows = int(row_count * TRAIN_FRACTION)
    calibration_rows = int(row_count * CALIBRATION_FRACTION)
    environment_seed = _derived_seed(global_seed, f"split:{environment}")
    permutation = np.random.default_rng(environment_seed).permutation(row_count)
    train_indices = tuple(sorted(int(index) for index in permutation[:train_rows]))
    calibration_end = train_rows + calibration_rows
    calibration_indices = tuple(
        sorted(int(index) for index in permutation[train_rows:calibration_end])
    )
    test_indices = tuple(sorted(int(index) for index in permutation[calibration_end:]))
    split = SplitManifest(
        environment_id=environment,
        global_seed=global_seed,
        environment_seed=environment_seed,
        strategy="deterministic_random_70_train_15_calibration_15_final_test",
        train_fraction=TRAIN_FRACTION,
        calibration_fraction=CALIBRATION_FRACTION,
        test_fraction=TEST_FRACTION,
        train_indices=train_indices,
        calibration_indices=calibration_indices,
        test_indices=test_indices,
        train_sample_ids=tuple(sample_ids[index] for index in train_indices),
        calibration_sample_ids=tuple(
            sample_ids[index] for index in calibration_indices
        ),
        test_sample_ids=tuple(sample_ids[index] for index in test_indices),
    )
    validate_split_manifest(split, row_count)
    return split


def validate_split_manifest(split: SplitManifest, row_count: int) -> None:
    train = set(split.train_indices)
    calibration = set(split.calibration_indices)
    test = set(split.test_indices)
    if train & calibration or train & test or calibration & test:
        raise ValueError("Train, calibration, and final-test indices must be disjoint.")
    if train | calibration | test != set(range(row_count)):
        raise ValueError("The split must cover every source row exactly once.")
    train_ids = set(split.train_sample_ids)
    calibration_ids = set(split.calibration_sample_ids)
    test_ids = set(split.test_sample_ids)
    if (
        train_ids & calibration_ids
        or train_ids & test_ids
        or calibration_ids & test_ids
    ):
        raise ValueError("Stable sample IDs cross split boundaries.")


def candidate_specs() -> tuple[CandidateSpec, ...]:
    """Declare the bounded candidate grid before observing validation results."""

    return (
        CandidateSpec("train_mean", "train_mean", {}, 0),
        CandidateSpec("train_median", "train_median", {}, 1),
        CandidateSpec("ridge_alpha_0_1", "ridge", {"alpha": 0.1}, 2),
        CandidateSpec("ridge_alpha_1", "ridge", {"alpha": 1.0}, 2),
        CandidateSpec("ridge_alpha_10", "ridge", {"alpha": 10.0}, 2),
        CandidateSpec(
            "hist_gradient_boosting_leaf31",
            "hist_gradient_boosting",
            {
                "learning_rate": 0.08,
                "max_iter": 200,
                "max_leaf_nodes": 31,
                "l2_regularization": 0.0,
            },
            3,
        ),
        CandidateSpec(
            "hist_gradient_boosting_slow",
            "hist_gradient_boosting",
            {
                "learning_rate": 0.05,
                "max_iter": 300,
                "max_leaf_nodes": 31,
                "l2_regularization": 0.1,
            },
            3,
        ),
        CandidateSpec(
            "hist_gradient_boosting_leaf63",
            "hist_gradient_boosting",
            {
                "learning_rate": 0.08,
                "max_iter": 200,
                "max_leaf_nodes": 63,
                "l2_regularization": 0.1,
            },
            3,
        ),
        CandidateSpec(
            "random_forest_leaf1",
            "random_forest",
            {
                "n_estimators": 96,
                "max_depth": 16,
                "min_samples_leaf": 1,
                "max_features": 1.0,
            },
            4,
        ),
        CandidateSpec(
            "random_forest_leaf3",
            "random_forest",
            {
                "n_estimators": 96,
                "max_depth": 16,
                "min_samples_leaf": 3,
                "max_features": 1.0,
            },
            4,
        ),
        CandidateSpec(
            "extra_trees_leaf1",
            "extra_trees",
            {
                "n_estimators": 96,
                "max_depth": 16,
                "min_samples_leaf": 1,
                "max_features": 1.0,
            },
            5,
        ),
        CandidateSpec(
            "extra_trees_leaf3",
            "extra_trees",
            {
                "n_estimators": 96,
                "max_depth": 16,
                "min_samples_leaf": 3,
                "max_features": 1.0,
            },
            5,
        ),
    )


def build_estimator(spec: CandidateSpec, random_seed: int) -> RegressorMixin:
    if spec.model_family == "train_mean":
        return DummyRegressor(strategy="mean")
    if spec.model_family == "train_median":
        return DummyRegressor(strategy="median")
    if spec.model_family == "ridge":
        return Ridge(**spec.hyperparameters)
    if spec.model_family == "random_forest":
        return RandomForestRegressor(
            **spec.hyperparameters,
            random_state=random_seed,
            n_jobs=-1,
        )
    if spec.model_family == "extra_trees":
        return ExtraTreesRegressor(
            **spec.hyperparameters,
            random_state=random_seed,
            n_jobs=-1,
        )
    if spec.model_family == "hist_gradient_boosting":
        return HistGradientBoostingRegressor(
            **spec.hyperparameters,
            early_stopping=False,
            random_state=random_seed,
        )
    raise ValueError(f"Unsupported model family: {spec.model_family}")


def regression_metrics(
    actual: Sequence[float], predicted: Sequence[float]
) -> dict[str, float]:
    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(predicted, dtype=float)
    if y_true.shape != y_pred.shape or y_true.size == 0:
        raise ValueError("Actual and predicted arrays must be nonempty and aligned.")
    mean_target = float(np.mean(y_true))
    if mean_target <= 0:
        raise ValueError("Normalized makespan metrics require a positive target mean.")
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(sqrt(mean_squared_error(y_true, y_pred)))
    under_mask = y_pred < y_true
    under_magnitudes = y_true[under_mask] - y_pred[under_mask]
    return {
        "mae": mae,
        "rmse": rmse,
        "r2": float(r2_score(y_true, y_pred)),
        "nmae": mae / mean_target,
        "nrmse": rmse / mean_target,
        "mean_target": mean_target,
        "under_prediction_rate": float(np.mean(under_mask)),
        "mean_under_prediction_magnitude": (
            float(np.mean(under_magnitudes)) if under_magnitudes.size else 0.0
        ),
        "mean_signed_error": float(np.mean(y_pred - y_true)),
    }


def _fit_model(
    spec: CandidateSpec,
    x_train: pd.DataFrame,
    y_train: pd.Series,
    random_seed: int,
) -> tuple[StandardScaler, RegressorMixin, float]:
    preprocessor = StandardScaler()
    transformed = preprocessor.fit_transform(x_train)
    estimator = build_estimator(spec, random_seed)
    started = perf_counter()
    estimator.fit(transformed, y_train.to_numpy(dtype=float))
    training_ms = (perf_counter() - started) * 1000
    return preprocessor, estimator, training_ms


def _predict(
    preprocessor: StandardScaler,
    estimator: RegressorMixin,
    features: pd.DataFrame,
) -> np.ndarray:
    return np.asarray(estimator.predict(preprocessor.transform(features)), dtype=float)


def cross_validate_candidate(
    spec: CandidateSpec,
    features: pd.DataFrame,
    target: pd.Series,
    random_seed: int,
) -> dict[str, Any]:
    """Evaluate one candidate using only the TRAIN partition."""

    fold = KFold(n_splits=CV_FOLDS, shuffle=True, random_state=random_seed)
    out_of_fold = np.empty(len(features), dtype=float)
    total_training_ms = 0.0
    total_inference_ms = 0.0
    fold_metrics = []
    for fold_number, (fit_indices, validation_indices) in enumerate(
        fold.split(features)
    ):
        fit_x = features.iloc[fit_indices]
        fit_y = target.iloc[fit_indices]
        validation_x = features.iloc[validation_indices]
        validation_y = target.iloc[validation_indices]
        preprocessor, estimator, training_ms = _fit_model(
            spec,
            fit_x,
            fit_y,
            random_seed + fold_number,
        )
        prediction_started = perf_counter()
        prediction = _predict(preprocessor, estimator, validation_x)
        inference_ms = (perf_counter() - prediction_started) * 1000
        out_of_fold[validation_indices] = prediction
        total_training_ms += training_ms
        total_inference_ms += inference_ms
        fold_metrics.append(regression_metrics(validation_y, prediction))
    metrics = regression_metrics(target, out_of_fold)
    return {
        "candidate_id": spec.candidate_id,
        "model_family": spec.model_family,
        "hyperparameters": spec.hyperparameters,
        "simplicity_order": spec.simplicity_order,
        "cv_seed": random_seed,
        "cv_folds": CV_FOLDS,
        "validation_metrics": metrics,
        "fold_metrics": fold_metrics,
        "training_duration_ms": total_training_ms,
        "validation_inference_duration_ms": total_inference_ms,
    }


def select_candidate(validation_results: Sequence[dict[str, Any]]) -> tuple[str, str]:
    if not validation_results:
        raise ValueError("At least one candidate result is required.")
    best_mae = min(result["validation_metrics"]["mae"] for result in validation_results)
    close_limit = best_mae + max(
        best_mae * SELECTION_CLOSE_RELATIVE_TOLERANCE,
        1e-12,
    )
    close_candidates = [
        result
        for result in validation_results
        if result["validation_metrics"]["mae"] <= close_limit
    ]
    selected = min(
        close_candidates,
        key=lambda result: (
            result["simplicity_order"],
            result["validation_metrics"]["mae"],
            result["validation_metrics"]["rmse"],
            result["training_duration_ms"],
            result["candidate_id"],
        ),
    )
    reason = (
        "Minimum TRAIN-only cross-validated MAE, with candidates within 0.5% "
        "treated as effectively tied and resolved by the predeclared simplicity order."
    )
    return str(selected["candidate_id"]), reason


def finite_sample_radius(scores: Sequence[float], coverage: float) -> tuple[float, int]:
    values = np.sort(np.asarray(scores, dtype=float))
    if values.size == 0 or not 0 < coverage < 1:
        raise ValueError(
            "A nonempty score set and coverage between zero and one are required."
        )
    rank = ceil((values.size + 1) * coverage)
    if rank > values.size:
        raise ValueError("Calibration sample is too small for the requested coverage.")
    return float(values[rank - 1]), rank


def calibrate_conformal(
    calibration_actual: Sequence[float],
    calibration_prediction: Sequence[float],
) -> dict[str, Any]:
    actual = np.asarray(calibration_actual, dtype=float)
    predicted = np.asarray(calibration_prediction, dtype=float)
    if actual.shape != predicted.shape or actual.size == 0:
        raise ValueError(
            "Calibration labels and predictions must be nonempty and aligned."
        )
    residuals = np.abs(actual - predicted)
    levels = {}
    for coverage in NOMINAL_COVERAGES:
        radius, rank = finite_sample_radius(residuals, coverage)
        levels[str(int(coverage * 100))] = {
            "nominal_coverage": coverage,
            "finite_sample_rank": rank,
            "radius": radius,
        }
    return {
        "method": "split_conformal_absolute_residual_symmetric",
        "lower_bound_policy": "truncate_at_zero_native_time_units",
        "calibration_rows": int(actual.size),
        "absolute_residual_quantiles": {
            str(level): float(np.quantile(residuals, level))
            for level in (0, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1)
        },
        "levels": levels,
    }


def interval_metrics(
    actual: Sequence[float],
    prediction: Sequence[float],
    radius: float,
    nominal_coverage: float,
) -> dict[str, float]:
    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(prediction, dtype=float)
    lower = np.maximum(0.0, y_pred - radius)
    upper = y_pred + radius
    widths = upper - lower
    mean_target = float(np.mean(y_true))
    return {
        "nominal_coverage": nominal_coverage,
        "empirical_coverage": float(np.mean((y_true >= lower) & (y_true <= upper))),
        "conservative_coverage_rate": float(np.mean(y_true <= upper)),
        "average_interval_width": float(np.mean(widths)),
        "median_interval_width": float(np.median(widths)),
        "normalized_interval_width": float(np.mean(widths) / mean_target),
    }


def support_analysis(
    train_features: pd.DataFrame,
    evaluation_features: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    train = train_features.to_numpy(dtype=float)
    evaluation = evaluation_features.to_numpy(dtype=float)
    minimum = np.min(train, axis=0)
    maximum = np.max(train, axis=0)
    mean = np.mean(train, axis=0)
    standard_deviation = np.std(train, axis=0)
    standard_deviation = np.where(standard_deviation == 0, 1.0, standard_deviation)
    train_distance = np.sqrt(
        np.mean(((train - mean) / standard_deviation) ** 2, axis=1)
    )
    evaluation_distance = np.sqrt(
        np.mean(((evaluation - mean) / standard_deviation) ** 2, axis=1)
    )
    distance_threshold = float(np.quantile(train_distance, 0.95))
    train_total = np.sum(train, axis=1)
    total_lower = float(np.quantile(train_total, 0.05))
    total_upper = float(np.quantile(train_total, 0.95))
    evaluation_total = np.sum(evaluation, axis=1)

    beyond_min_max = np.any((evaluation < minimum) | (evaluation > maximum), axis=1)
    high_distance = evaluation_distance > distance_threshold
    extreme_total = (evaluation_total < total_lower) | (evaluation_total > total_upper)
    edge = beyond_min_max | high_distance | extreme_total
    result = pd.DataFrame(
        {
            "support_class": np.where(edge, "EDGE_SUPPORT", "NORMAL_SUPPORT"),
            "beyond_train_feature_min_max": beyond_min_max,
            "high_normalized_distance": high_distance,
            "extreme_total_lot_load": extreme_total,
            "normalized_distance": evaluation_distance,
            "total_lot_load": evaluation_total,
        },
        index=evaluation_features.index,
    )
    reference = {
        "feature_minimum": dict(
            zip(train_features.columns, minimum.tolist(), strict=True)
        ),
        "feature_maximum": dict(
            zip(train_features.columns, maximum.tolist(), strict=True)
        ),
        "feature_mean": dict(zip(train_features.columns, mean.tolist(), strict=True)),
        "feature_standard_deviation": dict(
            zip(train_features.columns, standard_deviation.tolist(), strict=True)
        ),
        "normalized_distance_definition": "root_mean_square_feature_z_score",
        "normalized_distance_edge_threshold": distance_threshold,
        "total_lot_load_edge_bounds": [total_lower, total_upper],
        "edge_rule": (
            "Any feature outside TRAIN min/max, normalized distance above the TRAIN "
            "95th percentile, or total lot load outside TRAIN 5th/95th percentiles."
        ),
    }
    return result, reference


def benchmark_latency(
    preprocessor: StandardScaler,
    estimator: RegressorMixin,
    one_sample: pd.DataFrame,
) -> dict[str, float | int]:
    for _ in range(LATENCY_WARMUP_RUNS):
        _predict(preprocessor, estimator, one_sample)
    timings = []
    for _ in range(LATENCY_MEASURED_RUNS):
        started = perf_counter_ns()
        _predict(preprocessor, estimator, one_sample)
        timings.append((perf_counter_ns() - started) / 1_000_000)
    return {
        "warmup_runs": LATENCY_WARMUP_RUNS,
        "measured_runs": LATENCY_MEASURED_RUNS,
        "batch_rows": 1,
        "median_inference_ms": float(np.median(timings)),
        "p95_inference_ms": float(np.quantile(timings, 0.95)),
    }


def _safe_correlation(left: Sequence[float], right: Sequence[float]) -> float | None:
    x = np.asarray(left, dtype=float)
    y = np.asarray(right, dtype=float)
    if x.size < 2 or float(np.std(x)) == 0 or float(np.std(y)) == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def _subset_metrics(
    actual: np.ndarray,
    prediction: np.ndarray,
    mask: np.ndarray,
) -> dict[str, Any]:
    rows = int(np.sum(mask))
    if rows < MINIMUM_SUPPORT_GROUP_ROWS:
        return {
            "rows": rows,
            "enough_samples": False,
            "minimum_required_rows": MINIMUM_SUPPORT_GROUP_ROWS,
            "metrics": None,
        }
    return {
        "rows": rows,
        "enough_samples": True,
        "minimum_required_rows": MINIMUM_SUPPORT_GROUP_ROWS,
        "metrics": regression_metrics(actual[mask], prediction[mask]),
    }


def _sample_id_digest(sample_ids: Sequence[str]) -> str:
    return _hash_text("\n".join(sample_ids))


def _git_output(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    return completed.stdout.strip()


def _software_metadata() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor() or "not_reported_by_platform",
        "numpy": importlib.metadata.version("numpy"),
        "pandas": importlib.metadata.version("pandas"),
        "scikit_learn": importlib.metadata.version("scikit-learn"),
        "joblib": importlib.metadata.version("joblib"),
    }


def _read_environment(raw: bytes, manifest: dict[str, Any]) -> pd.DataFrame:
    if sha256(raw).hexdigest() != manifest["source_file_sha256"]:
        raise ValueError(f"Source hash mismatch for {manifest['source_file']}")
    if TARGET_COLUMN in manifest["feature_columns"]:
        raise ValueError("The target must never appear in the feature schema.")
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    expected_columns = [*manifest["feature_columns"], TARGET_COLUMN]
    if list(frame.columns) != expected_columns:
        raise ValueError(f"Schema mismatch for {manifest['source_file']}")
    if frame.isna().any().any():
        raise ValueError(f"Missing data found in {manifest['source_file']}")
    if len(frame) != manifest["row_count"]:
        raise ValueError(f"Row count mismatch for {manifest['source_file']}")
    return frame


def _validation_stability(
    selected_spec: CandidateSpec,
    features: pd.DataFrame,
    target: pd.Series,
    environment: str,
    global_seed: int,
) -> dict[str, Any]:
    seeds = (global_seed, global_seed + 1_000, global_seed + 2_000)
    results = []
    for stability_seed in seeds:
        cv_seed = _derived_seed(stability_seed, f"cv:{environment}")
        result = cross_validate_candidate(selected_spec, features, target, cv_seed)
        results.append(
            {
                "global_stability_seed": stability_seed,
                "cv_seed": cv_seed,
                **result["validation_metrics"],
            }
        )
    nmae_values = [result["nmae"] for result in results]
    return {
        "scope": "selected configuration on TRAIN only; calibration and final test remain unexposed",
        "results": results,
        "nmae_mean": float(np.mean(nmae_values)),
        "nmae_standard_deviation": float(np.std(nmae_values)),
        "nmae_minimum": float(np.min(nmae_values)),
        "nmae_maximum": float(np.max(nmae_values)),
    }


def evaluate_environment(
    raw: bytes,
    manifest: dict[str, Any],
    *,
    global_seed: int,
    artifact_root: Path,
    split_root: Path,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    environment = manifest["environment_id"]
    frame = _read_environment(raw, manifest)
    feature_columns = manifest["feature_columns"]
    features = frame.loc[:, feature_columns].astype(float)
    target = frame[TARGET_COLUMN].astype(float)
    sample_ids = stable_sample_ids(features, environment)
    split = create_split_manifest(sample_ids, environment, global_seed)
    split_path = split_root / f"{environment}.json"
    _write_json(
        split_path,
        {
            "schema_version": "tremblet-split-v1",
            "source_file": manifest["source_file"],
            "source_file_sha256": manifest["source_file_sha256"],
            "target_name": TARGET_NAME,
            "target_unit": TARGET_UNIT,
            "authorization_status": AUTHORIZATION_STATUS,
            **split.as_dict(),
        },
    )

    train_indices = list(split.train_indices)
    calibration_indices = list(split.calibration_indices)
    test_indices = list(split.test_indices)
    x_train = features.iloc[train_indices]
    y_train = target.iloc[train_indices]
    x_calibration = features.iloc[calibration_indices]
    y_calibration = target.iloc[calibration_indices]
    x_test = features.iloc[test_indices]
    y_test = target.iloc[test_indices]

    cv_seed = _derived_seed(global_seed, f"cv:{environment}")
    specs = candidate_specs()
    validation_results = [
        cross_validate_candidate(spec, x_train, y_train, cv_seed) for spec in specs
    ]
    selected_candidate_id, selection_reason = select_candidate(validation_results)
    selected_spec = next(
        spec for spec in specs if spec.candidate_id == selected_candidate_id
    )
    selected_validation = next(
        result
        for result in validation_results
        if result["candidate_id"] == selected_candidate_id
    )

    stability = None
    if manifest["benchmark_role"] == PRIMARY_ROLE:
        stability = _validation_stability(
            selected_spec,
            x_train,
            y_train,
            environment,
            global_seed,
        )

    final_model_seed = _derived_seed(global_seed, f"model:{environment}")
    preprocessor, estimator, selected_training_ms = _fit_model(
        selected_spec,
        x_train,
        y_train,
        final_model_seed,
    )
    calibration_prediction = _predict(preprocessor, estimator, x_calibration)
    conformal = calibrate_conformal(y_calibration, calibration_prediction)

    # This is the first and only selected-model access to the FINAL TEST partition.
    test_prediction = _predict(preprocessor, estimator, x_test)
    test_metrics = regression_metrics(y_test, test_prediction)
    interval_results = {}
    interval_bounds = {}
    for level, calibration_level in conformal["levels"].items():
        radius = calibration_level["radius"]
        interval_results[level] = interval_metrics(
            y_test,
            test_prediction,
            radius,
            calibration_level["nominal_coverage"],
        )
        interval_bounds[level] = {
            "lower": np.maximum(0.0, test_prediction - radius),
            "upper": test_prediction + radius,
        }

    mean_prediction = np.full(len(y_test), float(np.mean(y_train)))
    median_prediction = np.full(len(y_test), float(np.median(y_train)))
    mean_baseline_metrics = regression_metrics(y_test, mean_prediction)
    median_baseline_metrics = regression_metrics(y_test, median_prediction)

    support, support_reference = support_analysis(x_train, x_test)
    edge_mask = support["support_class"].eq("EDGE_SUPPORT").to_numpy()
    normal_mask = ~edge_mask
    support_metrics = {
        "NORMAL_SUPPORT": _subset_metrics(
            y_test.to_numpy(), test_prediction, normal_mask
        ),
        "EDGE_SUPPORT": _subset_metrics(y_test.to_numpy(), test_prediction, edge_mask),
    }
    absolute_error = np.abs(y_test.to_numpy() - test_prediction)
    error_analysis_summary = {
        "largest_absolute_error": float(np.max(absolute_error)),
        "absolute_error_p95": float(np.quantile(absolute_error, 0.95)),
        "error_vs_target_magnitude_correlation": _safe_correlation(
            absolute_error, y_test
        ),
        "error_vs_total_lot_load_correlation": _safe_correlation(
            absolute_error, support["total_lot_load"]
        ),
        "support_metrics": support_metrics,
    }
    latency = benchmark_latency(preprocessor, estimator, x_test.iloc[[0]])

    artifact_directory = artifact_root / environment
    artifact_directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(estimator, artifact_directory / "model.joblib")
    joblib.dump(preprocessor, artifact_directory / "preprocessing.joblib")
    conformal_artifact = {
        "schema_version": "tremblet-split-conformal-v1",
        "environment_id": environment,
        "dataset_doi": DATASET_DOI,
        "target_name": TARGET_NAME,
        "target_unit": TARGET_UNIT,
        "authorization_status": AUTHORIZATION_STATUS,
        "calibration_sample_id_sha256": _sample_id_digest(split.calibration_sample_ids),
        **conformal,
        "final_test_interval_results": interval_results,
        "coverage_claim_boundary": (
            "Coverage is empirical for solver-found makespan labels within this fixed "
            "benchmark environment; it is not coverage of unknown global optima or factory outcomes."
        ),
    }
    _write_json(artifact_directory / "conformal.json", conformal_artifact)

    primary_interval = interval_results["90"]
    result_row = {
        "environment_id": environment,
        "benchmark_role": manifest["benchmark_role"],
        "source_file": manifest["source_file"],
        "benchmark_instance": manifest["benchmark_instance"],
        "setup_regime": manifest["setup_regime"],
        "lot_size_support": f"{manifest['lot_size_support'][0]}-{manifest['lot_size_support'][1]}",
        "feature_count": manifest["feature_count"],
        "train_rows": len(train_indices),
        "calibration_rows": len(calibration_indices),
        "test_rows": len(test_indices),
        "best_model": selected_spec.model_family,
        "best_candidate_id": selected_spec.candidate_id,
        "validation_mae": selected_validation["validation_metrics"]["mae"],
        "validation_rmse": selected_validation["validation_metrics"]["rmse"],
        "validation_nmae": selected_validation["validation_metrics"]["nmae"],
        "mae": test_metrics["mae"],
        "rmse": test_metrics["rmse"],
        "r2": test_metrics["r2"],
        "nmae": test_metrics["nmae"],
        "nmae_pct": test_metrics["nmae"] * 100,
        "nrmse": test_metrics["nrmse"],
        "nrmse_pct": test_metrics["nrmse"] * 100,
        "mean_baseline_mae": mean_baseline_metrics["mae"],
        "mean_baseline_nmae": mean_baseline_metrics["nmae"],
        "median_baseline_mae": median_baseline_metrics["mae"],
        "median_baseline_nmae": median_baseline_metrics["nmae"],
        "under_prediction_rate": test_metrics["under_prediction_rate"],
        "mean_under_prediction_magnitude": test_metrics[
            "mean_under_prediction_magnitude"
        ],
        "normalized_mean_under_prediction_magnitude": (
            test_metrics["mean_under_prediction_magnitude"]
            / test_metrics["mean_target"]
        ),
        "normalized_mean_under_prediction_magnitude_pct": (
            test_metrics["mean_under_prediction_magnitude"]
            / test_metrics["mean_target"]
            * 100
        ),
        "largest_absolute_error": error_analysis_summary["largest_absolute_error"],
        "absolute_error_p95": error_analysis_summary["absolute_error_p95"],
        "error_vs_target_magnitude_correlation": error_analysis_summary[
            "error_vs_target_magnitude_correlation"
        ],
        "error_vs_total_lot_load_correlation": error_analysis_summary[
            "error_vs_total_lot_load_correlation"
        ],
        "nominal_coverage_90": primary_interval["nominal_coverage"],
        "empirical_coverage_90": primary_interval["empirical_coverage"],
        "conservative_coverage_rate": primary_interval["conservative_coverage_rate"],
        "average_interval_width_90": primary_interval["average_interval_width"],
        "median_interval_width_90": primary_interval["median_interval_width"],
        "normalized_interval_width_90": primary_interval["normalized_interval_width"],
        "normalized_interval_width_90_pct": primary_interval[
            "normalized_interval_width"
        ]
        * 100,
        "normal_support_rows": support_metrics["NORMAL_SUPPORT"]["rows"],
        "normal_support_nmae": (
            support_metrics["NORMAL_SUPPORT"]["metrics"]["nmae"]
            if support_metrics["NORMAL_SUPPORT"]["metrics"]
            else None
        ),
        "edge_support_rows": support_metrics["EDGE_SUPPORT"]["rows"],
        "edge_support_nmae": (
            support_metrics["EDGE_SUPPORT"]["metrics"]["nmae"]
            if support_metrics["EDGE_SUPPORT"]["metrics"]
            else None
        ),
        "median_inference_ms": latency["median_inference_ms"],
        "p95_inference_ms": latency["p95_inference_ms"],
        "training_duration_ms": selected_training_ms,
    }

    metadata = {
        "schema_version": "tremblet-offline-benchmark-artifact-v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "environment_id": environment,
        "dataset_doi": DATASET_DOI,
        "source_archive": SOURCE_ARCHIVE.as_posix(),
        "source_file": manifest["source_file"],
        "source_file_sha256": manifest["source_file_sha256"],
        "benchmark_role": manifest["benchmark_role"],
        "target_name": TARGET_NAME,
        "target_unit": TARGET_UNIT,
        "target_optimality_claim": "solver-found; global optimality is not asserted",
        "feature_columns": feature_columns,
        "feature_count": len(feature_columns),
        "target_excluded_from_features": TARGET_COLUMN not in feature_columns,
        "train_rows": len(train_indices),
        "calibration_rows": len(calibration_indices),
        "test_rows": len(test_indices),
        "split_manifest": split_path.as_posix(),
        "data_usage": {
            "model_and_hyperparameter_selection": "TRAIN-only 3-fold cross-validation",
            "selected_point_model_fit": "TRAIN only",
            "conformal_residual_calibration": "CALIBRATION only",
            "final_metrics": "FINAL TEST only after selection and interval method were frozen",
            "train_sample_id_sha256": _sample_id_digest(split.train_sample_ids),
            "calibration_sample_id_sha256": _sample_id_digest(
                split.calibration_sample_ids
            ),
            "test_sample_id_sha256": _sample_id_digest(split.test_sample_ids),
        },
        "global_random_seed": global_seed,
        "model_random_seed": final_model_seed,
        "model_class": type(estimator).__name__,
        "model_family": selected_spec.model_family,
        "selected_candidate_id": selected_spec.candidate_id,
        "selected_hyperparameters": selected_spec.hyperparameters,
        "selection_metric": "TRAIN-only cross-validated MAE",
        "selection_policy": selection_reason,
        "validation_results": validation_results,
        "validation_stability": stability,
        "selected_model_training_duration_ms": selected_training_ms,
        "final_test_results": result_row,
        "all_interval_results": interval_results,
        "ood_support_reference": support_reference,
        "error_analysis_summary": error_analysis_summary,
        "latency_benchmark": latency,
        "preprocessing_class": type(preprocessor).__name__,
        "preprocessing_fit_partition": "TRAIN only",
        "authorization_status": AUTHORIZATION_STATUS,
        "authorized_for_runtime_promise": False,
        "runtime_integration_performed": False,
        "git_commit": _git_output("rev-parse", "HEAD"),
        "working_tree_dirty_at_start": bool(_git_output("status", "--porcelain")),
        "software_and_machine": _software_metadata(),
        "reproduction_command": EXACT_COMMAND,
        "claim_boundary": [
            "in-instance plan-level solver-found makespan estimation only",
            "not actual factory processing time",
            "not an unseen-environment or unseen-factory generalization result",
            "not authorized for automatic customer promises",
        ],
    }
    _write_json(artifact_directory / "metadata.json", metadata)

    validation_rows = []
    for validation in validation_results:
        validation_rows.append(
            {
                "environment_id": environment,
                "benchmark_role": manifest["benchmark_role"],
                "candidate_id": validation["candidate_id"],
                "model_family": validation["model_family"],
                "hyperparameters_json": json.dumps(
                    validation["hyperparameters"], sort_keys=True
                ),
                **validation["validation_metrics"],
                "training_duration_ms": validation["training_duration_ms"],
                "validation_inference_duration_ms": validation[
                    "validation_inference_duration_ms"
                ],
                "selected": validation["candidate_id"] == selected_candidate_id,
            }
        )

    actual = y_test.to_numpy(dtype=float)
    residual = test_prediction - actual
    primary_lower = interval_bounds["90"]["lower"]
    primary_upper = interval_bounds["90"]["upper"]
    error_rows = []
    error_order = np.argsort(-absolute_error)
    rank_by_position = np.empty(len(error_order), dtype=int)
    rank_by_position[error_order] = np.arange(1, len(error_order) + 1)
    for position, source_index in enumerate(test_indices):
        error_rows.append(
            {
                "environment_id": environment,
                "benchmark_role": manifest["benchmark_role"],
                "source_file": manifest["source_file"],
                "source_row_index": source_index,
                "sample_id": sample_ids[source_index],
                "actual_solver_found_makespan": actual[position],
                "predicted_solver_found_makespan": test_prediction[position],
                "lower_bound_90": primary_lower[position],
                "upper_bound_90": primary_upper[position],
                "signed_error": residual[position],
                "absolute_error": absolute_error[position],
                "absolute_error_rank_within_environment": int(
                    rank_by_position[position]
                ),
                "error_direction": (
                    "UNDER_PREDICTION"
                    if residual[position] < 0
                    else "OVER_PREDICTION"
                    if residual[position] > 0
                    else "EXACT"
                ),
                "under_prediction_magnitude": max(0.0, -residual[position]),
                "covered_by_upper_bound_90": bool(
                    actual[position] <= primary_upper[position]
                ),
                **support.iloc[position].to_dict(),
            }
        )
    return result_row, validation_rows, error_rows


def macro_summary(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    frame = pd.DataFrame(results)
    metrics = [
        "nmae",
        "nrmse",
        "r2",
        "empirical_coverage_90",
        "conservative_coverage_rate",
        "normalized_interval_width_90",
        "under_prediction_rate",
        "normalized_mean_under_prediction_magnitude",
        "median_inference_ms",
        "p95_inference_ms",
        "normal_support_nmae",
        "edge_support_nmae",
    ]
    return {
        "environment_count": len(frame),
        "macro_mean": {metric: float(frame[metric].mean()) for metric in metrics},
        "macro_median": {metric: float(frame[metric].median()) for metric in metrics},
        "selected_model_counts": dict(Counter(frame["best_model"])),
    }


def family_validation_summary(
    validation_results: Sequence[dict[str, Any]],
    benchmark_role: str,
) -> dict[str, Any]:
    frame = pd.DataFrame(validation_results)
    scoped = frame.loc[frame["benchmark_role"].eq(benchmark_role)].copy()
    if scoped.empty:
        raise ValueError(f"No validation results found for {benchmark_role}")
    best_configuration = (
        scoped.sort_values(
            ["environment_id", "model_family", "nmae", "rmse", "candidate_id"],
            kind="stable",
        )
        .groupby(["environment_id", "model_family"], as_index=False)
        .first()
    )
    families = {}
    for family, group in best_configuration.groupby("model_family", sort=True):
        selected_environments = scoped.loc[
            scoped["model_family"].eq(family) & scoped["selected"].astype(bool),
            "environment_id",
        ].nunique()
        families[str(family)] = {
            "environment_count": len(group),
            "best_configuration_validation_nmae_mean": float(group["nmae"].mean()),
            "best_configuration_validation_nmae_median": float(group["nmae"].median()),
            "best_configuration_validation_nmae_standard_deviation": float(
                group["nmae"].std(ddof=0)
            ),
            "best_configuration_validation_nmae_maximum": float(group["nmae"].max()),
            "selected_environment_count": int(selected_environments),
        }
    nonbaseline_families = {
        name: values
        for name, values in families.items()
        if name not in {"train_mean", "train_median"}
    }
    most_consistent = min(
        nonbaseline_families,
        key=lambda name: (
            nonbaseline_families[name]["best_configuration_validation_nmae_mean"],
            nonbaseline_families[name][
                "best_configuration_validation_nmae_standard_deviation"
            ],
            name,
        ),
    )
    return {
        "scope": "best declared configuration per family and environment; TRAIN-only cross-validation",
        "families": families,
        "most_consistent_nonbaseline_family": most_consistent,
        "consistency_definition": (
            "Lowest macro mean validation NMAE; standard deviation and family name break ties."
        ),
    }


def adaptation_decision(primary_results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    frame = pd.DataFrame(primary_results)
    best_baseline = frame[["mean_baseline_nmae", "median_baseline_nmae"]].min(axis=1)
    macro_model_nmae = float(frame["nmae"].mean())
    macro_baseline_nmae = float(best_baseline.mean())
    relative_improvement = 1 - macro_model_nmae / macro_baseline_nmae
    checks = {
        "macro_nmae_at_most_5_percent": macro_model_nmae <= 0.05,
        "every_environment_nmae_at_most_10_percent": bool(frame["nmae"].le(0.10).all()),
        "macro_relative_nmae_improvement_over_best_simple_baseline_at_least_20_percent": (
            relative_improvement >= 0.20
        ),
        "macro_90_interval_coverage_between_88_and_92_percent": (
            0.88 <= float(frame["empirical_coverage_90"].mean()) <= 0.92
        ),
        "minimum_conservative_coverage_at_least_93_percent": (
            float(frame["conservative_coverage_rate"].min()) >= 0.93
        ),
        "every_environment_p95_inference_below_100_ms": bool(
            frame["p95_inference_ms"].lt(100).all()
        ),
    }
    return {
        "decision": (
            "PROCEED_TO_ARCHITECTURE_ADAPTATION"
            if all(checks.values())
            else "DO_NOT_PROCEED"
        ),
        "predeclared_evidence_checks": checks,
        "macro_model_nmae": macro_model_nmae,
        "macro_best_simple_baseline_nmae": macro_baseline_nmae,
        "relative_nmae_improvement_over_best_simple_baseline": relative_improvement,
        "scope": (
            "Decision only authorizes review/design of a separate plan-level architecture. "
            "It does not authorize runtime integration or customer promises."
        ),
    }


def _format_headline_table(results: Sequence[dict[str, Any]]) -> list[str]:
    lines = [
        "| Environment | Best model | MAE | RMSE | NMAE | NRMSE | R² | 90% coverage | Norm. width | Median ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in results:
        lines.append(
            "| `{environment_id}` | {best_model} | {mae:.3f} | {rmse:.3f} | "
            "{nmae_pct:.3f}% | {nrmse_pct:.3f}% | {r2:.5f} | "
            "{coverage:.2f}% | {width:.3f}% | {latency:.4f} |".format(
                environment_id=row["environment_id"],
                best_model=row["best_model"],
                mae=row["mae"],
                rmse=row["rmse"],
                nmae_pct=row["nmae_pct"],
                nrmse_pct=row["nrmse_pct"],
                r2=row["r2"],
                coverage=row["empirical_coverage_90"] * 100,
                width=row["normalized_interval_width_90"] * 100,
                latency=row["median_inference_ms"],
            )
        )
    return lines


def _macro_table(summary: dict[str, Any]) -> list[str]:
    mean = summary["macro_mean"]
    median = summary["macro_median"]
    return [
        "| Aggregate | NMAE | NRMSE | R² | 90% coverage | Conservative coverage | Norm. width | Under-rate | Norm. under magnitude | Median ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        (
            f"| Macro mean | {mean['nmae'] * 100:.3f}% | {mean['nrmse'] * 100:.3f}% | "
            f"{mean['r2']:.5f} | {mean['empirical_coverage_90'] * 100:.2f}% | "
            f"{mean['conservative_coverage_rate'] * 100:.2f}% | "
            f"{mean['normalized_interval_width_90'] * 100:.3f}% | "
            f"{mean['under_prediction_rate'] * 100:.2f}% | "
            f"{mean['normalized_mean_under_prediction_magnitude'] * 100:.3f}% | "
            f"{mean['median_inference_ms']:.4f} |"
        ),
        (
            f"| Macro median | {median['nmae'] * 100:.3f}% | {median['nrmse'] * 100:.3f}% | "
            f"{median['r2']:.5f} | {median['empirical_coverage_90'] * 100:.2f}% | "
            f"{median['conservative_coverage_rate'] * 100:.2f}% | "
            f"{median['normalized_interval_width_90'] * 100:.3f}% | "
            f"{median['under_prediction_rate'] * 100:.2f}% | "
            f"{median['normalized_mean_under_prediction_magnitude'] * 100:.3f}% | "
            f"{median['median_inference_ms']:.4f} |"
        ),
    ]


def _format_error_table(results: Sequence[dict[str, Any]]) -> list[str]:
    lines = [
        "| Environment | Under-rate | Mean under | Norm. mean under | Abs. error p95 | Max abs. error | Corr(error,target) | Corr(error,load) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in results:
        target_correlation = row["error_vs_target_magnitude_correlation"]
        load_correlation = row["error_vs_total_lot_load_correlation"]
        lines.append(
            "| `{environment_id}` | {under_rate:.2f}% | {mean_under:.3f} | "
            "{normalized_under:.3f}% | {p95:.3f} | {maximum:.3f} | {target_corr} | "
            "{load_corr} |".format(
                environment_id=row["environment_id"],
                under_rate=row["under_prediction_rate"] * 100,
                mean_under=row["mean_under_prediction_magnitude"],
                normalized_under=row["normalized_mean_under_prediction_magnitude"]
                * 100,
                p95=row["absolute_error_p95"],
                maximum=row["largest_absolute_error"],
                target_corr=(
                    f"{target_correlation:.4f}"
                    if target_correlation is not None
                    else "n/a"
                ),
                load_corr=(
                    f"{load_correlation:.4f}" if load_correlation is not None else "n/a"
                ),
            )
        )
    return lines


def _format_family_validation_table(summary: dict[str, Any]) -> list[str]:
    lines = [
        "| Model family | Validation NMAE mean | Median | Std. dev. | Worst environment | Selected environments |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for family, values in sorted(
        summary["families"].items(),
        key=lambda item: item[1]["best_configuration_validation_nmae_mean"],
    ):
        lines.append(
            f"| `{family}` | "
            f"{values['best_configuration_validation_nmae_mean'] * 100:.3f}% | "
            f"{values['best_configuration_validation_nmae_median'] * 100:.3f}% | "
            f"{values['best_configuration_validation_nmae_standard_deviation'] * 100:.3f}% | "
            f"{values['best_configuration_validation_nmae_maximum'] * 100:.3f}% | "
            f"{values['selected_environment_count']} |"
        )
    return lines


def _write_report(
    path: Path,
    primary_results: list[dict[str, Any]],
    supplementary_results: list[dict[str, Any]],
    primary_summary: dict[str, Any],
    supplementary_summary: dict[str, Any],
    primary_family_validation: dict[str, Any],
    decision: dict[str, Any],
) -> None:
    primary_frame = pd.DataFrame(primary_results)
    most_common_model, selected_count = Counter(
        primary_frame["best_model"]
    ).most_common(1)[0]
    most_consistent_model = primary_family_validation[
        "most_consistent_nonbaseline_family"
    ]
    consistent_metrics = primary_family_validation["families"][most_consistent_model]
    macro = primary_summary["macro_mean"]
    normalized_mean_under = float(
        primary_frame["normalized_mean_under_prediction_magnitude"].mean()
    )
    edge_comparable = primary_frame.dropna(
        subset=["edge_support_nmae", "normal_support_nmae"]
    )
    edge_delta = (
        float(
            (
                edge_comparable["edge_support_nmae"]
                - edge_comparable["normal_support_nmae"]
            ).mean()
        )
        if len(edge_comparable)
        else None
    )
    checks = decision["predeclared_evidence_checks"]
    check_lines = [
        f"- {'PASS' if passed else 'FAIL'} — `{name}`"
        for name, passed in checks.items()
    ]
    report_lines = [
        "# Phase 6B offline makespan benchmark",
        "",
        "## Decision",
        "",
        f"**{decision['decision']}**",
        "",
        (
            "This decision is limited to designing/reviewing a separate plan-level capacity "
            "architecture. Every artifact remains `OFFLINE_BENCHMARK_ONLY`; no runtime promise "
            "authorization is granted."
        ),
        "",
        "## Experimental contract",
        "",
        (
            "The experiment estimates `solver_found_plan_makespan` in "
            "`native_fjsp_time_unit` for new lot-size vectors within a known fixed FJSP "
            "environment. It does not estimate job processing hours, factory lead time, or a "
            "globally proven optimum."
        ),
        "",
        (
            "Each environment is modeled independently. The deterministic split is 70% TRAIN, 15% "
            "CALIBRATION, and 15% untouched FINAL TEST. Candidate and hyperparameter selection uses "
            "3-fold CV only inside TRAIN. Split-conformal residuals use only CALIBRATION. FINAL TEST "
            "is evaluated once after both choices are frozen."
        ),
        "",
        (
            "The bounded candidate grid contains train mean, train median, Ridge, Random Forest, "
            "Extra Trees, and Histogram Gradient Boosting. XGBoost was installed but excluded: the "
            "required scikit-learn ensembles already cover nonlinear tabular models, and another "
            "framework was not justified for this bounded competition experiment."
        ),
        "",
        "## Primary results — nine setup-enabled Hurink environments",
        "",
        *_format_headline_table(primary_results),
        "",
        *_macro_table(primary_summary),
        "",
        (
            f"Selected-family frequency: `{most_common_model}` in {selected_count}/9 environments; "
            f"full counts are `{primary_summary['selected_model_counts']}`."
        ),
        "",
        "### Cross-environment validation consistency",
        "",
        *_format_family_validation_table(primary_family_validation),
        "",
        (
            f"By the predeclared consistency definition (lowest macro mean TRAIN-only validation "
            f"NMAE), `{most_consistent_model}` is the most consistent non-baseline family at "
            f"{consistent_metrics['best_configuration_validation_nmae_mean'] * 100:.3f}% mean "
            f"and {consistent_metrics['best_configuration_validation_nmae_standard_deviation'] * 100:.3f}% "
            f"standard deviation. `{most_common_model}` still won the per-environment selection "
            f"policy most often ({selected_count}/9); these are distinct statements."
        ),
        "",
        "## Baseline comparison",
        "",
        (
            f"Macro NMAE of selected models was {decision['macro_model_nmae'] * 100:.3f}%, versus "
            f"{decision['macro_best_simple_baseline_nmae'] * 100:.3f}% for the better of train "
            f"mean/median in each environment. Relative reduction: "
            f"{decision['relative_nmae_improvement_over_best_simple_baseline'] * 100:.2f}%."
        ),
        "",
        "## Uncertainty and safety-oriented error",
        "",
        (
            f"Macro empirical coverage of the nominal 90% interval was "
            f"{macro['empirical_coverage_90'] * 100:.2f}%. Macro conservative upper-bound "
            f"coverage was {macro['conservative_coverage_rate'] * 100:.2f}%, with normalized "
            f"interval width {macro['normalized_interval_width_90'] * 100:.3f}%."
        ),
        "",
        (
            f"Point predictions under-estimated the solver-found target in "
            f"{macro['under_prediction_rate'] * 100:.2f}% of primary test rows. The environment-"
            f"macro normalized mean magnitude among under-predicted rows was "
            f"{normalized_mean_under * 100:.3f}% of that environment's mean target. "
            "This is why future safety analysis must consume the upper interval rather than the "
            "point estimate. Conservative coverage is not an end-to-end business false-safe rate."
        ),
        "",
        "Raw native-unit magnitudes are meaningful only within their own environment:",
        "",
        *_format_error_table(primary_results),
        "",
        "## Support-edge analysis",
        "",
        (
            "`EDGE_SUPPORT` means at least one feature lies outside the TRAIN min/max, RMS "
            "feature-z distance exceeds the TRAIN 95th percentile, or total lot load lies outside "
            "the TRAIN 5th/95th percentiles. It is a pragmatic support flag, not statistical confidence."
        ),
        "",
        (
            f"The mean EDGE minus NORMAL NMAE difference across environments with sufficient "
            f"samples was {edge_delta * 100:.3f} percentage points."
            if edge_delta is not None
            else "No environment had enough rows in both support groups for a stable comparison."
        ),
        "",
        (
            "Per-row predictions, largest-error ranks, under/over direction, lot load, support flags, "
            "and 90% bounds are in `evaluation/tremblet_error_analysis.csv`."
        ),
        "",
        "## Inference latency",
        "",
        (
            f"Primary macro-median single-row inference latency was "
            f"{primary_summary['macro_median']['median_inference_ms']:.4f} ms; macro mean p95 "
            f"was {primary_summary['macro_mean']['p95_inference_ms']:.4f} ms on the recorded "
            "evaluation machine. This measures ML preprocessing plus prediction only. No speedup "
            "claim against CP Optimizer is made because equivalent solver runs were not timed locally."
        ),
        "",
        "## Supplementary robustness results",
        "",
        "The thirteen setupless files remain separate from the headline benchmark.",
        "",
        *_format_headline_table(supplementary_results),
        "",
        *_macro_table(supplementary_summary),
        "",
        "## Validation-level stability",
        "",
        (
            "For every primary environment, the selected configuration was re-evaluated with three "
            "deterministic 3-fold seeds using TRAIN only. These results are in each environment's "
            "`metadata.json`; neither CALIBRATION nor FINAL TEST was exposed."
        ),
        "",
        "## Predeclared architecture-adaptation evidence checks",
        "",
        *check_lines,
        "",
        "## Answers required by Phase 6B",
        "",
        (
            "1. **Does ML materially beat mean/median?** "
            f"{'Yes' if decision['relative_nmae_improvement_over_best_simple_baseline'] >= 0.20 else 'No'}; "
            f"macro normalized-error reduction was "
            f"{decision['relative_nmae_improvement_over_best_simple_baseline'] * 100:.2f}%."
        ),
        (
            f"2. **Most consistent family:** `{most_consistent_model}` by macro TRAIN-only "
            f"validation NMAE ({consistent_metrics['best_configuration_validation_nmae_mean'] * 100:.3f}% "
            f"mean, {consistent_metrics['best_configuration_validation_nmae_standard_deviation'] * 100:.3f}% "
            f"standard deviation). `{most_common_model}` was selected most often ({selected_count}/9)."
        ),
        (
            f"3. **Primary error:** macro NMAE {macro['nmae'] * 100:.3f}% and macro NRMSE "
            f"{macro['nrmse'] * 100:.3f}%; per-environment values remain the authoritative view."
        ),
        (
            f"4. **Conformal coverage:** macro empirical 90% coverage was "
            f"{macro['empirical_coverage_90'] * 100:.2f}%."
        ),
        (
            f"5. **Under-prediction:** point under-rate was {macro['under_prediction_rate'] * 100:.2f}%; "
            f"90% upper-bound coverage was {macro['conservative_coverage_rate'] * 100:.2f}%."
        ),
        (
            f"6. **Interactive latency:** all-environment p95-below-100-ms gate was "
            f"{'met' if checks['every_environment_p95_inference_below_100_ms'] else 'not met'}; "
            "this does not compare against solver runtime."
        ),
        f"7. **Architecture decision:** `{decision['decision']}` within the stated scope.",
        "",
        "## Artifacts and reproducibility",
        "",
        (
            "Each `artifacts/benchmarks/tremblet/<environment_id>/` directory contains "
            "`model.joblib`, `preprocessing.joblib`, `conformal.json`, and `metadata.json`. Exact split "
            "indices and stable feature-derived sample IDs are under `evaluation/splits/`."
        ),
        "",
        "```powershell",
        EXACT_COMMAND,
        "```",
        "",
        (
            "Deterministic seeds reproduce splits and model calculations where supported. Wall-clock "
            "training/inference timing and timestamps naturally vary by machine and run."
        ),
        "",
        "## Supported claim",
        "",
        (
            "“Machine-learning models were evaluated for plan-level solver-found makespan estimation "
            "within known Flexible Job Shop benchmark environments using separate training, calibration, "
            "and untouched test samples, with empirical split-conformal uncertainty evaluation.”"
        ),
        "",
        "## Forbidden claims and stop boundary",
        "",
        (
            "This benchmark does not establish actual factory processing time, hours, unseen-factory "
            "generalization, Indonesian SME validation, global label optimality, production readiness, "
            "or automatic promise safety. No API, frontend, Phase 5, CP-SAT constraint, decision state, "
            "runtime artifact, or authorization was changed."
        ),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")


def run_benchmark(
    *,
    seed: int,
    archive_path: Path = SOURCE_ARCHIVE,
    qualification_profile_path: Path = QUALIFICATION_PROFILE,
    artifact_root: Path = ARTIFACT_ROOT,
    evaluation_root: Path = EVALUATION_ROOT,
    report_path: Path = REPORT_PATH,
) -> dict[str, Any]:
    profile = json.loads(qualification_profile_path.read_text(encoding="utf-8"))
    if (
        sha256(archive_path.read_bytes()).hexdigest()
        != profile["source"]["archive"]["sha256"]
    ):
        raise ValueError(
            "Archive SHA-256 differs from the qualified Phase 6A-B source."
        )
    environments = environment_manifest(profile)
    primary = [item for item in environments if item["benchmark_role"] == PRIMARY_ROLE]
    supplementary = [
        item for item in environments if item["benchmark_role"] == SUPPLEMENTARY_ROLE
    ]
    if len(primary) != 9 or len(supplementary) != 13:
        raise ValueError(
            "Expected nine primary and thirteen supplementary environments."
        )

    evaluation_root.mkdir(parents=True, exist_ok=True)
    split_root = evaluation_root / "splits"
    split_root.mkdir(parents=True, exist_ok=True)
    _write_json(
        evaluation_root / "tremblet_primary_environments.json",
        {
            "schema_version": "tremblet-primary-environments-v1",
            "dataset_doi": DATASET_DOI,
            "target_name": TARGET_NAME,
            "target_unit": TARGET_UNIT,
            "authorization_status": AUTHORIZATION_STATUS,
            "environments": primary,
        },
    )

    primary_results: list[dict[str, Any]] = []
    supplementary_results: list[dict[str, Any]] = []
    validation_rows: list[dict[str, Any]] = []
    error_rows: list[dict[str, Any]] = []

    with ZipFile(archive_path) as source:
        print("Running PRIMARY benchmark environments", flush=True)
        for number, manifest in enumerate(primary, start=1):
            print(
                f"[PRIMARY {number}/{len(primary)}] {manifest['environment_id']}",
                flush=True,
            )
            result, validation, errors = evaluate_environment(
                source.read(manifest["source_file"]),
                manifest,
                global_seed=seed,
                artifact_root=artifact_root,
                split_root=split_root,
            )
            primary_results.append(result)
            validation_rows.extend(validation)
            error_rows.extend(errors)

        _write_results_csv(
            evaluation_root / "tremblet_primary_results.csv", primary_results
        )
        print(
            "Primary benchmark complete; starting SUPPLEMENTARY robustness", flush=True
        )
        for number, manifest in enumerate(supplementary, start=1):
            print(
                f"[SUPPLEMENTARY {number}/{len(supplementary)}] "
                f"{manifest['environment_id']}",
                flush=True,
            )
            result, validation, errors = evaluate_environment(
                source.read(manifest["source_file"]),
                manifest,
                global_seed=seed,
                artifact_root=artifact_root,
                split_root=split_root,
            )
            supplementary_results.append(result)
            validation_rows.extend(validation)
            error_rows.extend(errors)

    _write_results_csv(
        evaluation_root / "tremblet_supplementary_results.csv",
        supplementary_results,
    )
    _write_results_csv(
        evaluation_root / "tremblet_validation_results.csv", validation_rows
    )
    error_frame = pd.DataFrame(error_rows).sort_values(
        ["benchmark_role", "environment_id", "absolute_error_rank_within_environment"],
        kind="stable",
    )
    error_frame.to_csv(
        evaluation_root / "tremblet_error_analysis.csv",
        index=False,
        lineterminator="\n",
    )

    primary_macro = macro_summary(primary_results)
    supplementary_macro = macro_summary(supplementary_results)
    primary_family_validation = family_validation_summary(validation_rows, PRIMARY_ROLE)
    supplementary_family_validation = family_validation_summary(
        validation_rows, SUPPLEMENTARY_ROLE
    )
    decision = adaptation_decision(primary_results)
    summary = {
        "schema_version": "tremblet-offline-benchmark-summary-v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "dataset_doi": DATASET_DOI,
        "source_archive_sha256": profile["source"]["archive"]["sha256"],
        "experimental_regime": "IN_INSTANCE_GENERALIZATION",
        "target_name": TARGET_NAME,
        "target_unit": TARGET_UNIT,
        "target_optimality_claim": "solver-found; global optimality is not asserted",
        "global_random_seed": seed,
        "split_strategy": {
            "train_fraction": TRAIN_FRACTION,
            "calibration_fraction": CALIBRATION_FRACTION,
            "final_test_fraction": TEST_FRACTION,
            "model_selection": "3-fold cross-validation within TRAIN only",
            "uncertainty_calibration": "CALIBRATION only",
            "final_evaluation": "untouched FINAL TEST only",
        },
        "candidate_grid": [asdict(spec) for spec in candidate_specs()],
        "optional_xgboost": {
            "installed": importlib.util.find_spec("xgboost") is not None,
            "included": False,
            "reason": (
                "Required scikit-learn linear and ensemble families already provide a bounded, "
                "portable comparison; another framework was not justified for this MVP benchmark."
            ),
        },
        "primary": {
            "environment_count": len(primary_results),
            "results_file": "evaluation/tremblet_primary_results.csv",
            "macro": primary_macro,
            "family_validation": primary_family_validation,
        },
        "supplementary": {
            "environment_count": len(supplementary_results),
            "results_file": "evaluation/tremblet_supplementary_results.csv",
            "macro": supplementary_macro,
            "family_validation": supplementary_family_validation,
        },
        "error_analysis_file": "evaluation/tremblet_error_analysis.csv",
        "validation_results_file": "evaluation/tremblet_validation_results.csv",
        "split_directory": "evaluation/splits",
        "artifact_root": artifact_root.as_posix(),
        "authorization_status": AUTHORIZATION_STATUS,
        "authorized_for_runtime_promise": False,
        "runtime_integration_performed": False,
        "architecture_adaptation": decision,
        "software_and_machine": _software_metadata(),
        "git_commit": _git_output("rev-parse", "HEAD"),
        "working_tree_dirty_at_start": bool(_git_output("status", "--porcelain")),
        "reproduction_command": EXACT_COMMAND,
    }
    _write_json(evaluation_root / "tremblet_benchmark_summary.json", summary)
    _write_report(
        report_path,
        primary_results,
        supplementary_results,
        primary_macro,
        supplementary_macro,
        primary_family_validation,
        decision,
    )
    print(f"Benchmark decision: {decision['decision']}", flush=True)
    print("Authorization status: OFFLINE_BENCHMARK_ONLY", flush=True)
    return summary


def _enrich_stored_results(
    results: pd.DataFrame,
    errors: pd.DataFrame,
    artifact_root: Path,
) -> list[dict[str, Any]]:
    derived_columns = [
        "normalized_mean_under_prediction_magnitude",
        "normalized_mean_under_prediction_magnitude_pct",
        "largest_absolute_error",
        "absolute_error_p95",
        "error_vs_target_magnitude_correlation",
        "error_vs_total_lot_load_correlation",
    ]
    for index, row in results.iterrows():
        environment = str(row["environment_id"])
        environment_errors = errors.loc[errors["environment_id"].eq(environment)]
        if len(environment_errors) != int(row["test_rows"]):
            raise ValueError(
                f"Stored error rows do not match FINAL TEST for {environment}"
            )
        mean_target = float(row["mae"]) / float(row["nmae"])
        normalized_under = float(row["mean_under_prediction_magnitude"]) / mean_target
        absolute_error = environment_errors["absolute_error"].to_numpy(dtype=float)
        target = environment_errors["actual_solver_found_makespan"].to_numpy(
            dtype=float
        )
        load = environment_errors["total_lot_load"].to_numpy(dtype=float)
        derived = {
            "normalized_mean_under_prediction_magnitude": normalized_under,
            "normalized_mean_under_prediction_magnitude_pct": normalized_under * 100,
            "largest_absolute_error": float(np.max(absolute_error)),
            "absolute_error_p95": float(np.quantile(absolute_error, 0.95)),
            "error_vs_target_magnitude_correlation": _safe_correlation(
                absolute_error, target
            ),
            "error_vs_total_lot_load_correlation": _safe_correlation(
                absolute_error, load
            ),
        }
        for column, value in derived.items():
            results.loc[index, column] = value

        metadata_path = artifact_root / environment / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["final_test_results"].update(derived)
        metadata["reporting_refresh"] = {
            "refreshed_at_utc": datetime.now(UTC).isoformat(),
            "source": "stored FINAL TEST predictions in evaluation/tremblet_error_analysis.csv",
            "final_test_repredicted": False,
            "purpose": (
                "Normalize under-prediction magnitude across environment scales and expose "
                "stored error correlations without retraining or retuning."
            ),
        }
        metadata["reproduction_command"] = EXACT_COMMAND
        _write_json(metadata_path, metadata)

    missing = [column for column in derived_columns if column not in results.columns]
    if missing:
        raise ValueError(f"Failed to derive reporting fields: {missing}")
    return results.to_dict(orient="records")


def refresh_existing_outputs(
    *,
    artifact_root: Path = ARTIFACT_ROOT,
    evaluation_root: Path = EVALUATION_ROOT,
    report_path: Path = REPORT_PATH,
) -> dict[str, Any]:
    """Refresh derived reports from stored predictions without test re-prediction."""

    primary_path = evaluation_root / "tremblet_primary_results.csv"
    supplementary_path = evaluation_root / "tremblet_supplementary_results.csv"
    error_path = evaluation_root / "tremblet_error_analysis.csv"
    summary_path = evaluation_root / "tremblet_benchmark_summary.json"
    for required in (primary_path, supplementary_path, error_path, summary_path):
        if not required.exists():
            raise FileNotFoundError(
                f"Required completed benchmark artifact is missing: {required}"
            )

    errors = pd.read_csv(error_path)
    primary_frame = pd.read_csv(primary_path)
    supplementary_frame = pd.read_csv(supplementary_path)
    primary_results = _enrich_stored_results(primary_frame, errors, artifact_root)
    supplementary_results = _enrich_stored_results(
        supplementary_frame, errors, artifact_root
    )
    _write_results_csv(primary_path, primary_results)
    _write_results_csv(supplementary_path, supplementary_results)

    primary_macro = macro_summary(primary_results)
    supplementary_macro = macro_summary(supplementary_results)
    validation_results = pd.read_csv(
        evaluation_root / "tremblet_validation_results.csv"
    ).to_dict(orient="records")
    primary_family_validation = family_validation_summary(
        validation_results, PRIMARY_ROLE
    )
    supplementary_family_validation = family_validation_summary(
        validation_results, SUPPLEMENTARY_ROLE
    )
    decision = adaptation_decision(primary_results)
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["primary"]["macro"] = primary_macro
    summary["primary"]["family_validation"] = primary_family_validation
    summary["supplementary"]["macro"] = supplementary_macro
    summary["supplementary"]["family_validation"] = supplementary_family_validation
    summary["architecture_adaptation"] = decision
    summary["reporting_refresh"] = {
        "refreshed_at_utc": datetime.now(UTC).isoformat(),
        "source": "stored FINAL TEST predictions",
        "final_test_repredicted": False,
    }
    summary["reproduction_command"] = EXACT_COMMAND
    _write_json(summary_path, summary)
    _write_report(
        report_path,
        primary_results,
        supplementary_results,
        primary_macro,
        supplementary_macro,
        primary_family_validation,
        decision,
    )
    print("Refreshed reports from stored predictions; FINAL TEST was not re-predicted.")
    print(f"Benchmark decision remains: {decision['decision']}")
    return summary


def _write_results_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(path, index=False, lineterminator="\n")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--archive", type=Path, default=SOURCE_ARCHIVE)
    parser.add_argument(
        "--qualification-profile",
        type=Path,
        default=QUALIFICATION_PROFILE,
    )
    parser.add_argument("--artifact-root", type=Path, default=ARTIFACT_ROOT)
    parser.add_argument("--evaluation-root", type=Path, default=EVALUATION_ROOT)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    parser.add_argument(
        "--refresh-existing",
        action="store_true",
        help="Refresh derived reports from stored predictions without retraining.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.refresh_existing:
        refresh_existing_outputs(
            artifact_root=args.artifact_root,
            evaluation_root=args.evaluation_root,
            report_path=args.report,
        )
        return
    run_benchmark(
        seed=args.seed,
        archive_path=args.archive,
        qualification_profile_path=args.qualification_profile,
        artifact_root=args.artifact_root,
        evaluation_root=args.evaluation_root,
        report_path=args.report,
    )


if __name__ == "__main__":
    main()
