"""Offline Phase 6B.1 safety calibration for frozen Tremblet point models.

This module deliberately never reads final-test targets and never trains or replaces a
point model.  It uses the existing TRAIN-fitted models and the existing CALIBRATION
partition to compare upper-bound calibration methods.  Its evidence is diagnostic,
not confirmatory.
"""

from __future__ import annotations

import argparse
import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import ceil
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from ai.training import tremblet_benchmark as benchmark

PHASE6B_ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet")
SAFETY_ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet_safety")
EVALUATION_ROOT = Path("evaluation")
SPLIT_ROOT = Path("evaluation/splits")
RUNTIME_ARTIFACT_ROOT = Path("ai/artifacts/processing_time_v1")
REPORT_PATH = Path("docs/PHASE6B1_SAFETY_CALIBRATION.md")

RESULTS_PATH = EVALUATION_ROOT / "tremblet_safety_calibration_results.csv"
DIAGNOSTICS_PATH = EVALUATION_ROOT / "tremblet_safety_diagnostics.csv"
SUMMARY_PATH = EVALUATION_ROOT / "tremblet_safety_summary.json"
FRESH_TEST_PATH = EVALUATION_ROOT / "tremblet_fresh_safety_test.csv"
PHASE6B_PROTECTED_EVALUATION_FILES = (
    Path("ai/training/tremblet_benchmark.py"),
    Path("docs/PHASE6B_MAKESPAN_BENCHMARK.md"),
    EVALUATION_ROOT / "tremblet_primary_results.csv",
    EVALUATION_ROOT / "tremblet_supplementary_results.csv",
    EVALUATION_ROOT / "tremblet_validation_results.csv",
    EVALUATION_ROOT / "tremblet_error_analysis.csv",
    EVALUATION_ROOT / "tremblet_benchmark_summary.json",
    EVALUATION_ROOT / "tremblet_primary_environments.json",
)

SCHEMA_VERSION = "tremblet-safety-calibration-v1"
AUTHORIZATION_STATUS = "OFFLINE_BENCHMARK_ONLY"
OLD_FINAL_TEST_STATUS = "EXPOSED_HISTORICAL_TEST"
EVIDENCE_ROLE = "CALIBRATION_CROSSFIT_DIAGNOSTIC_NOT_CONFIRMATORY"
FRESH_EVIDENCE_STATUS = "NO_FRESH_CONFIRMATORY_HOLDOUT_AVAILABLE"
SELECTED_METHOD_ID = "one_sided_upper_95"
CALIBRATION_CROSSFIT_FOLDS = 5
SAFETY_GATE_MINIMUM_COVERAGE = 0.93
EXACT_COMMAND = (
    r".\.venv\Scripts\python.exe -m ai.training.tremblet_safety --seed 42"
)


@dataclass(frozen=True)
class SafetyMethod:
    method_id: str
    score_type: str
    nominal_coverage: float
    comparison_role: str


def safety_methods() -> tuple[SafetyMethod, ...]:
    """Return the candidates declared before inspecting safety diagnostics."""

    return (
        SafetyMethod(
            method_id="existing_symmetric_upper_90",
            score_type="absolute_residual",
            nominal_coverage=0.90,
            comparison_role="Phase 6B upper-bound comparator",
        ),
        SafetyMethod(
            method_id="one_sided_upper_90",
            score_type="signed_underprediction_residual",
            nominal_coverage=0.90,
            comparison_role="one-sided efficiency comparator",
        ),
        SafetyMethod(
            method_id="one_sided_upper_95",
            score_type="signed_underprediction_residual",
            nominal_coverage=0.95,
            comparison_role="predeclared safety-oriented candidate",
        ),
    )


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): file_sha256(path)
        for path in sorted(item for item in root.rglob("*") if item.is_file())
    }


def protected_phase6b_evaluation_hashes() -> dict[str, str]:
    paths = [*PHASE6B_PROTECTED_EVALUATION_FILES, *sorted(SPLIT_ROOT.glob("*.json"))]
    missing = [path.as_posix() for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing protected Phase 6B evaluation files: {missing}")
    return {path.as_posix(): file_sha256(path) for path in paths}


def finite_sample_quantile(
    scores: Sequence[float], coverage: float
) -> tuple[float, int]:
    values = np.sort(np.asarray(scores, dtype=float))
    if values.size == 0 or not np.all(np.isfinite(values)):
        raise ValueError("Conformal scores must be nonempty and finite.")
    if not 0 < coverage < 1:
        raise ValueError("Coverage must be strictly between zero and one.")
    rank = ceil((values.size + 1) * coverage)
    if rank > values.size:
        raise ValueError("Calibration sample is too small for this coverage.")
    return float(values[rank - 1]), rank


def conformity_scores(
    actual: Sequence[float], prediction: Sequence[float], score_type: str
) -> np.ndarray:
    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(prediction, dtype=float)
    if y_true.shape != y_pred.shape or y_true.size == 0:
        raise ValueError("Actual values and predictions must be nonempty and aligned.")
    if score_type == "absolute_residual":
        return np.abs(y_true - y_pred)
    if score_type == "signed_underprediction_residual":
        return y_true - y_pred
    raise ValueError(f"Unknown score type: {score_type}")


def upper_safety_metrics(
    actual: Sequence[float],
    prediction: Sequence[float],
    upper_bound: Sequence[float],
) -> dict[str, float | int]:
    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(prediction, dtype=float)
    upper = np.asarray(upper_bound, dtype=float)
    if y_true.shape != y_pred.shape or y_true.shape != upper.shape or y_true.size == 0:
        raise ValueError("Actual, prediction, and upper-bound arrays must align.")
    if not np.all(np.isfinite(y_true)) or not np.all(np.isfinite(upper)):
        raise ValueError("Safety metrics require finite values.")

    miss = np.maximum(y_true - upper, 0.0)
    positive_miss = miss[miss > 0]
    mean_target = float(np.mean(y_true))
    if mean_target <= 0:
        raise ValueError("The native-unit target mean must be positive.")
    return {
        "row_count": int(y_true.size),
        "upper_coverage_rate": float(np.mean(y_true <= upper)),
        "miss_rate": float(np.mean(miss > 0)),
        "miss_count": int(positive_miss.size),
        "mean_miss_magnitude_native_unit": (
            float(np.mean(positive_miss)) if positive_miss.size else 0.0
        ),
        "p95_miss_magnitude_native_unit": (
            float(np.quantile(positive_miss, 0.95)) if positive_miss.size else 0.0
        ),
        "mean_upper_margin_native_unit": float(np.mean(upper - y_pred)),
        "normalized_upper_bound_width": float(np.mean(upper - y_pred) / mean_target),
    }


def crossfit_upper_bounds(
    actual: Sequence[float],
    prediction: Sequence[float],
    method: SafetyMethod,
    *,
    random_seed: int,
    folds: int = CALIBRATION_CROSSFIT_FOLDS,
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Evaluate calibration nonconformity on held-out CALIBRATION folds."""

    y_true = np.asarray(actual, dtype=float)
    y_pred = np.asarray(prediction, dtype=float)
    if y_true.shape != y_pred.shape or y_true.size < folds * 2:
        raise ValueError("Aligned calibration data with at least two rows/fold is required.")
    scores = conformity_scores(y_true, y_pred, method.score_type)
    upper = np.full(y_true.shape, np.nan, dtype=float)
    fold_records: list[dict[str, Any]] = []
    splitter = KFold(n_splits=folds, shuffle=True, random_state=random_seed)
    for fold_number, (fit_indices, heldout_indices) in enumerate(splitter.split(y_true), 1):
        quantile, rank = finite_sample_quantile(
            scores[fit_indices], method.nominal_coverage
        )
        upper[heldout_indices] = y_pred[heldout_indices] + quantile
        fold_records.append(
            {
                "fold": fold_number,
                "quantile_fit_rows": int(fit_indices.size),
                "diagnostic_rows": int(heldout_indices.size),
                "finite_sample_rank": rank,
                "upper_margin_native_unit": quantile,
            }
        )
    if np.isnan(upper).any():
        raise AssertionError("Every calibration row must receive one held-out upper bound.")
    return upper, fold_records


def select_safety_method(
    results: Sequence[dict[str, Any]], expected_environment_count: int
) -> tuple[str, str]:
    expected_methods = {method.method_id for method in safety_methods()}
    observed = {
        str(row["method_id"]): sum(
            candidate["method_id"] == row["method_id"] for candidate in results
        )
        for row in results
    }
    if set(observed) != expected_methods or any(
        count != expected_environment_count for count in observed.values()
    ):
        raise ValueError("Every declared method must be evaluated in every environment.")
    reason = (
        "One-sided signed residuals align the bound with the asymmetric cost of "
        "underestimating capacity. The 95% level is selected over 90% to provide "
        "finite-sample margin above the predeclared 93% safety gate; calibration "
        "cross-fit diagnostics describe the width tradeoff but do not make this "
        "choice confirmatory."
    )
    return SELECTED_METHOD_ID, reason


def _sample_id_digest(sample_ids: Sequence[str]) -> str:
    return sha256("\n".join(sample_ids).encode("utf-8")).hexdigest()


def _load_split(environment: str) -> dict[str, Any]:
    path = SPLIT_ROOT / f"{environment}.json"
    split = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "train_indices",
        "calibration_indices",
        "test_indices",
        "train_sample_ids",
        "calibration_sample_ids",
        "test_sample_ids",
    }
    if not required.issubset(split):
        raise ValueError(f"Incomplete split manifest: {path}")
    train = set(split["train_indices"])
    calibration = set(split["calibration_indices"])
    test = set(split["test_indices"])
    if train & calibration or train & test or calibration & test:
        raise ValueError(f"Split overlap detected in {environment}.")
    return split


def _validate_sample_identity(
    features: pd.DataFrame, environment: str, split: dict[str, Any]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    sample_ids = benchmark.stable_sample_ids(features, environment)
    train_ids = tuple(sample_ids[index] for index in split["train_indices"])
    calibration_ids = tuple(
        sample_ids[index] for index in split["calibration_indices"]
    )
    if train_ids != tuple(split["train_sample_ids"]):
        raise ValueError(f"TRAIN sample identity changed for {environment}.")
    if calibration_ids != tuple(split["calibration_sample_ids"]):
        raise ValueError(f"CALIBRATION sample identity changed for {environment}.")
    return train_ids, calibration_ids


def _load_frame(raw: bytes, manifest: dict[str, Any]) -> pd.DataFrame:
    if sha256(raw).hexdigest() != manifest["source_file_sha256"]:
        raise ValueError(f"Source file hash changed: {manifest['source_file']}")
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    expected = [*manifest["feature_columns"], benchmark.TARGET_COLUMN]
    if list(frame.columns) != expected:
        raise ValueError(f"Source schema changed: {manifest['source_file']}")
    return frame


def _load_classes(
    train_features: pd.DataFrame, calibration_features: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, Any]]:
    support, support_reference = benchmark.support_analysis(
        train_features, calibration_features
    )
    train_load = train_features.sum(axis=1).to_numpy(dtype=float)
    lower, upper = np.quantile(train_load, [1 / 3, 2 / 3])
    calibration_load = calibration_features.sum(axis=1).to_numpy(dtype=float)
    load_class = np.where(
        calibration_load <= lower,
        "LOW_LOT_LOAD",
        np.where(calibration_load <= upper, "MEDIUM_LOT_LOAD", "HIGH_LOT_LOAD"),
    )
    classes = support.copy()
    classes["lot_load_class"] = load_class
    return classes, {
        "lot_load_definition": "sum of all product lot-size features",
        "lot_load_train_tertile_thresholds": [float(lower), float(upper)],
        "support_reference": support_reference,
    }


def _diagnostic_rows(
    *,
    environment: str,
    method: SafetyMethod,
    actual: np.ndarray,
    prediction: np.ndarray,
    upper_bound: np.ndarray,
    classes: pd.DataFrame,
) -> list[dict[str, Any]]:
    rows = []
    dimensions = {
        "lot_load": classes["lot_load_class"].to_numpy(),
        "support": classes["support_class"].to_numpy(),
    }
    for dimension, labels in dimensions.items():
        for group in sorted(set(labels)):
            mask = labels == group
            metrics = upper_safety_metrics(
                actual[mask], prediction[mask], upper_bound[mask]
            )
            rows.append(
                {
                    "environment_id": environment,
                    "method_id": method.method_id,
                    "score_type": method.score_type,
                    "nominal_coverage": method.nominal_coverage,
                    "evidence_role": EVIDENCE_ROLE,
                    "diagnostic_dimension": dimension,
                    "diagnostic_group": group,
                    **metrics,
                }
            )
    return rows


def _evaluate_environment(
    raw: bytes,
    manifest: dict[str, Any],
    *,
    global_seed: int,
    frozen_hashes: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    environment = manifest["environment_id"]
    frame = _load_frame(raw, manifest)
    features = frame.loc[:, manifest["feature_columns"]].astype(float)
    split = _load_split(environment)
    train_ids, calibration_ids = _validate_sample_identity(features, environment, split)

    # These are the only target indices accessed in Phase 6B.1. TRAIN labels are not
    # used by the calibration methods; they remain named here solely to document that
    # the frozen point model's support reference comes from TRAIN features.
    train_indices = list(split["train_indices"])
    calibration_indices = list(split["calibration_indices"])
    x_train = features.iloc[train_indices]
    x_calibration = features.iloc[calibration_indices]
    y_calibration = frame[benchmark.TARGET_COLUMN].iloc[calibration_indices].to_numpy(
        dtype=float
    )

    artifact_directory = PHASE6B_ARTIFACT_ROOT / environment
    model_path = artifact_directory / "model.joblib"
    preprocessing_path = artifact_directory / "preprocessing.joblib"
    conformal_path = artifact_directory / "conformal.json"
    metadata_path = artifact_directory / "metadata.json"
    for path in (model_path, preprocessing_path, conformal_path, metadata_path):
        relative = path.relative_to(PHASE6B_ARTIFACT_ROOT).as_posix()
        if frozen_hashes.get(relative) != file_sha256(path):
            raise ValueError(f"Frozen Phase 6B artifact hash mismatch: {path}")

    preprocessor = joblib.load(preprocessing_path)
    estimator = joblib.load(model_path)
    prediction = benchmark._predict(preprocessor, estimator, x_calibration)
    classes, diagnostic_reference = _load_classes(x_train, x_calibration)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    existing_conformal = json.loads(conformal_path.read_text(encoding="utf-8"))

    result_rows: list[dict[str, Any]] = []
    diagnostic_rows: list[dict[str, Any]] = []
    method_artifacts: dict[str, Any] = {}
    for method in safety_methods():
        scores = conformity_scores(y_calibration, prediction, method.score_type)
        full_quantile, full_rank = finite_sample_quantile(
            scores, method.nominal_coverage
        )
        diagnostic_seed = benchmark._derived_seed(
            global_seed, f"safety-crossfit:{environment}:{method.method_id}"
        )
        crossfit_upper, fold_records = crossfit_upper_bounds(
            y_calibration,
            prediction,
            method,
            random_seed=diagnostic_seed,
        )
        metrics = upper_safety_metrics(
            y_calibration, prediction, crossfit_upper
        )
        stored_radius = None
        stored_radius_matches = None
        if method.method_id == "existing_symmetric_upper_90":
            stored_radius = float(existing_conformal["levels"]["90"]["radius"])
            stored_radius_matches = bool(
                np.isclose(full_quantile, stored_radius, rtol=0.0, atol=1e-9)
            )
            if not stored_radius_matches:
                raise ValueError(
                    f"Existing symmetric calibration could not be reproduced: {environment}"
                )

        result_rows.append(
            {
                "environment_id": environment,
                "benchmark_role": manifest["benchmark_role"],
                "method_id": method.method_id,
                "score_type": method.score_type,
                "nominal_coverage": method.nominal_coverage,
                "comparison_role": method.comparison_role,
                "evidence_role": EVIDENCE_ROLE,
                "target_name": benchmark.TARGET_NAME,
                "target_unit": benchmark.TARGET_UNIT,
                "calibration_rows": len(calibration_indices),
                "calibration_crossfit_folds": CALIBRATION_CROSSFIT_FOLDS,
                "full_calibration_finite_sample_rank": full_rank,
                "full_calibration_upper_margin_native_unit": full_quantile,
                "stored_phase6b_radius_native_unit": stored_radius,
                "stored_phase6b_radius_matches": stored_radius_matches,
                **metrics,
            }
        )
        diagnostic_rows.extend(
            _diagnostic_rows(
                environment=environment,
                method=method,
                actual=y_calibration,
                prediction=prediction,
                upper_bound=crossfit_upper,
                classes=classes,
            )
        )
        method_artifacts[method.method_id] = {
            "score_type": method.score_type,
            "residual_formula": (
                "absolute(actual - prediction)"
                if method.score_type == "absolute_residual"
                else "actual - prediction"
            ),
            "upper_bound_formula": "prediction + finite_sample_quantile",
            "nominal_coverage": method.nominal_coverage,
            "full_calibration_rows": len(calibration_indices),
            "finite_sample_rank": full_rank,
            "upper_margin_native_unit": full_quantile,
            "calibration_crossfit": {
                "fold_count": CALIBRATION_CROSSFIT_FOLDS,
                "random_seed": diagnostic_seed,
                "folds": fold_records,
                "metrics": metrics,
            },
        }

    artifact = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "environment_id": environment,
        "source_file": manifest["source_file"],
        "source_file_sha256": manifest["source_file_sha256"],
        "target_name": benchmark.TARGET_NAME,
        "target_unit": benchmark.TARGET_UNIT,
        "target_optimality_claim": "solver-found; global optimality is not asserted",
        "authorization_status": AUTHORIZATION_STATUS,
        "authorized_for_runtime_promise": False,
        "point_model_status": "FROZEN_PHASE6B_TRAIN_ONLY",
        "frozen_point_model": {
            "model_path": model_path.as_posix(),
            "model_sha256": frozen_hashes[
                model_path.relative_to(PHASE6B_ARTIFACT_ROOT).as_posix()
            ],
            "preprocessing_path": preprocessing_path.as_posix(),
            "preprocessing_sha256": frozen_hashes[
                preprocessing_path.relative_to(PHASE6B_ARTIFACT_ROOT).as_posix()
            ],
            "selected_candidate_id": metadata["selected_candidate_id"],
            "model_family": metadata["model_family"],
        },
        "sample_use": {
            "train_features": (
                "support and load diagnostic thresholds only; point model was already "
                "fitted in Phase 6B"
            ),
            "train_labels": "not accessed by Phase 6B.1",
            "calibration_features_and_labels": (
                "method comparison by held-out calibration cross-fit; final selected "
                "quantile fit on all calibration rows"
            ),
            "old_final_test_features": "not accessed",
            "old_final_test_labels": "not accessed",
            "old_final_test_status": OLD_FINAL_TEST_STATUS,
            "train_sample_id_sha256": _sample_id_digest(train_ids),
            "calibration_sample_id_sha256": _sample_id_digest(calibration_ids),
            "test_sample_id_sha256_recorded_only": _sample_id_digest(
                split["test_sample_ids"]
            ),
        },
        "selected_method_id": SELECTED_METHOD_ID,
        "methods": method_artifacts,
        "diagnostic_reference": diagnostic_reference,
    }
    return result_rows, diagnostic_rows, artifact


def _macro_method_summary(results: pd.DataFrame) -> dict[str, Any]:
    summary = {}
    for method_id, rows in results.groupby("method_id", sort=True):
        summary[str(method_id)] = {
            "environment_count": len(rows),
            "macro_mean_upper_coverage_rate": float(
                rows["upper_coverage_rate"].mean()
            ),
            "minimum_environment_upper_coverage_rate": float(
                rows["upper_coverage_rate"].min()
            ),
            "macro_mean_miss_rate": float(rows["miss_rate"].mean()),
            "macro_mean_miss_magnitude_native_unit": float(
                rows["mean_miss_magnitude_native_unit"].mean()
            ),
            "macro_mean_p95_miss_magnitude_native_unit": float(
                rows["p95_miss_magnitude_native_unit"].mean()
            ),
            "macro_mean_normalized_upper_bound_width": float(
                rows["normalized_upper_bound_width"].mean()
            ),
        }
    return summary


def _selected_diagnostic_summary(
    diagnostics: pd.DataFrame, selected_method: str
) -> list[dict[str, Any]]:
    selected = diagnostics[diagnostics["method_id"] == selected_method]
    rows = []
    for (dimension, group), values in selected.groupby(
        ["diagnostic_dimension", "diagnostic_group"], sort=True
    ):
        rows.append(
            {
                "diagnostic_dimension": str(dimension),
                "diagnostic_group": str(group),
                "environment_count": len(values),
                "total_rows": int(values["row_count"].sum()),
                "macro_mean_upper_coverage_rate": float(
                    values["upper_coverage_rate"].mean()
                ),
                "minimum_environment_group_upper_coverage_rate": float(
                    values["upper_coverage_rate"].min()
                ),
                "macro_mean_miss_rate": float(values["miss_rate"].mean()),
                "macro_mean_normalized_upper_bound_width": float(
                    values["normalized_upper_bound_width"].mean()
                ),
            }
        )
    return rows


def _fresh_evidence_audit() -> dict[str, Any]:
    return {
        "status": FRESH_EVIDENCE_STATUS,
        "checked_at_utc": "2026-08-17T10:35:45.1507118Z",
        "authoritative_sources_checked": [
            {
                "source": "Zenodo record API",
                "url": "https://zenodo.org/api/records/8081180",
                "record_id": 8081180,
                "version_doi": "10.5281/zenodo.8081180",
                "concept_doi": "10.5281/zenodo.8081179",
            },
            {
                "source": "Zenodo official versions endpoint",
                "url": "https://zenodo.org/api/records/8081180/versions",
                "version_count": 1,
                "version_record_ids": [8081180],
                "files": [
                    {
                        "name": "IJPR_lot-sizes_instance.zip",
                        "bytes": 26141932,
                        "md5": "25c15b893c5972cc386e6adb34e67ff6",
                    }
                ],
            },
            {
                "source": "peer-reviewed article data-availability statement",
                "url": "https://doi.org/10.1080/00207543.2023.2245918",
                "declared_data_url": "https://doi.org/10.5281/zenodo.8081180",
            },
        ],
        "additional_official_release_found": False,
        "authoritative_generation_possible": False,
        "generation_blockers": [
            "The official record exposes only the already-used CSV archive.",
            "The archive does not contain the scheduling instance generator or complete routing, processing-time, and setup-time inputs.",
            "The archive does not identify a reproducible CP Optimizer version, parameter set, random seed, per-sample solver status, best bound, or optimality gap.",
            "Substituting OR-Tools or another solver would change label semantics and is forbidden.",
        ],
        "fresh_test_file_created": False,
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_report(summary: dict[str, Any], results: pd.DataFrame) -> None:
    selected = summary["method_comparison"][SELECTED_METHOD_ID]
    p = "".join
    diagnostic_table_lines = []
    for item in summary["conditional_diagnostics"]["selected_method_summary"]:
        diagnostic_table_lines.append(
            "| {dimension} | {group} | {rows:,} | {coverage:.2%} | "
            "{minimum:.2%} | {miss:.2%} | {width:.3%} |".format(
                dimension=item["diagnostic_dimension"],
                group=item["diagnostic_group"],
                rows=item["total_rows"],
                coverage=item["macro_mean_upper_coverage_rate"],
                minimum=item["minimum_environment_group_upper_coverage_rate"],
                miss=item["macro_mean_miss_rate"],
                width=item["macro_mean_normalized_upper_bound_width"],
            )
        )
    rows = [
        "# Phase 6B.1 safety-oriented uncertainty recovery",
        "",
        "## Decision",
        "",
        f"**`{summary['final_decision']}`.**",
        "",
        p(
            (
                "The selected calibration method is one-sided conformal at 95% nominal ",
                "coverage, using `actual - prediction` residuals and the native-unit upper ",
                "bound `prediction + q`. It is more aligned with the asymmetric harm of ",
                "underestimating capacity than the old symmetric 90% interval. The evidence ",
                "is still calibration-only, so it cannot reopen the architecture gate.",
            )
        ),
        "",
        "## Frozen point models and phase boundary",
        "",
        p(
            (
                "All nine primary Phase 6B point models and preprocessors were loaded by ",
                "recorded SHA-256 and were not retrained or overwritten. The prior Phase 6B ",
                "artifacts and evaluation files are unchanged. Runtime processing-time ",
                "artifacts are also unchanged. No API, optimizer, frontend, runtime inference, ",
                "or Phase 5 policy was modified.",
            )
        ),
        "",
        p(
            (
                "Target semantics remain `solver_found_plan_makespan` in ",
                "`native_fjsp_time_unit`; global optimality is not asserted.",
            )
        ),
        "",
        "## Sample-use protocol",
        "",
        p(
            (
                "- Phase 6B TRAIN: already used to fit each frozen point model. In this phase ",
                "only TRAIN features define support and lot-load diagnostic thresholds; TRAIN ",
                "labels are not accessed.",
            )
        ),
        p(
            (
                "- Phase 6B CALIBRATION: used for five-fold held-out cross-fit diagnostics. ",
                "For each fold, the conformal quantile is fitted on the other four folds and ",
                "measured on the held-out fold. After the method is fixed, all CALIBRATION ",
                "residuals produce the stored deployment-independent offline quantile.",
            )
        ),
        p(
            (
                "- Phase 6B FINAL TEST: reclassified as `EXPOSED_HISTORICAL_TEST`. Neither its ",
                "features nor labels are accessed. It is not used for method choice, tuning, ",
                "gate evaluation, or a confirmatory claim.",
            )
        ),
        p(
            (
                "- No row is moved between the frozen TRAIN, CALIBRATION, and old FINAL TEST ",
                "partitions.",
            )
        ),
        "",
        p(
            (
                "The five-fold values below are internal resampling diagnostics. They are not ",
                "independent generalization guarantees.",
            )
        ),
        "",
        "## Calibration-only method comparison",
        "",
        "| Method | Nominal | Macro upper coverage | Minimum environment coverage | Miss rate | Normalized upper width |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for method in safety_methods():
        item = summary["method_comparison"][method.method_id]
        rows.append(
            "| {method} | {nominal:.1%} | {macro:.2%} | {minimum:.2%} | "
            "{miss:.2%} | {width:.3%} |".format(
                method=method.method_id,
                nominal=method.nominal_coverage,
                macro=item["macro_mean_upper_coverage_rate"],
                minimum=item["minimum_environment_upper_coverage_rate"],
                miss=item["macro_mean_miss_rate"],
                width=item["macro_mean_normalized_upper_bound_width"],
            )
        )
    rows.extend(
        [
            "",
            p(
                (
                    "For the selected method, the mean conditional miss magnitude across ",
                    f"environments is {selected['macro_mean_miss_magnitude_native_unit']:.3f} ",
                    "native units and the mean per-environment P95 miss magnitude is ",
                    f"{selected['macro_mean_p95_miss_magnitude_native_unit']:.3f}. Miss ",
                    "magnitudes are conditional on an upper-bound miss; zero is reported if a ",
                    "group has no miss.",
                )
            ),
            "",
            p(
                (
                    "The selected 95% method intentionally uses more upper margin than the ",
                    "90% methods. That is a capacity-protection tradeoff, not free accuracy. ",
                    "The exact environment and low/medium/high lot-load plus edge/normal ",
                    "diagnostics are in `evaluation/tremblet_safety_diagnostics.csv`.",
                )
            ),
            "",
            "## Selected-method conditional diagnostics",
            "",
            "| Dimension | Group | Rows | Macro coverage | Minimum environment-group coverage | Miss rate | Normalized upper width |",
            "|---|---|---:|---:|---:|---:|---:|",
            *diagnostic_table_lines,
            "",
            "These slices use TRAIN-feature thresholds and remain diagnostics, not conditional coverage guarantees.",
            "",
            "## Fresh blind evidence",
            "",
            f"Status: **`{FRESH_EVIDENCE_STATUS}`**.",
            "",
            p(
                (
                    "The official Zenodo versions endpoint was checked on 2026-08-17 and ",
                    "returned exactly one version: record 8081180 with the same single ZIP ",
                    "already used in Phase 6B. The peer-reviewed article points to that same ",
                    "record. No additional official release was found.",
                )
            ),
            "",
            p(
                (
                    "Fresh CP Optimizer labels cannot be generated faithfully from the ",
                    "available material. The ZIP lacks a complete generator and solver ",
                    "provenance (version, parameters, seed, status, bound, and gap). OR-Tools ",
                    "was not substituted. Therefore ",
                    "`evaluation/tremblet_fresh_safety_test.csv` was not created.",
                )
            ),
            "",
            "## Gate interpretation",
            "",
            p(
                (
                    "The original gate remains minimum conservative upper coverage of 93% ",
                    "across every qualified primary environment. The selected method's ",
                    "calibration cross-fit diagnostic minimum is ",
                    f"{selected['minimum_environment_upper_coverage_rate']:.2%}. This can ",
                    "support a `METHOD_PROMISING_BUT_NOT_CONFIRMATORY` decision, but only a ",
                    "fresh blind test with matching label semantics may produce PASS. The ",
                    "current result does not authorize runtime integration or customer ",
                    "promises.",
                )
            ),
            "",
            "## Reproduction",
            "",
            "```powershell",
            EXACT_COMMAND,
            "```",
            "",
            p(
                (
                    "The command is offline-only. It reads the frozen Phase 6B artifacts, ",
                    "source archive, split manifests, and CALIBRATION rows; it performs no ",
                    "network access.",
                )
            ),
            "",
            "## Limitations",
            "",
            "- No fresh confirmatory holdout exists.",
            "- Cross-fit folds reuse one finite calibration pool and are diagnostic.",
            "- Conditional groups are post-hoc slices, not coverage guarantees.",
            "- Coverage remains environment-specific; no cross-instance claim is made.",
            "- Targets are solver-found makespans without per-row status, bound, or gap.",
            "- Benchmark evidence remains offline-only and cannot authorize promises.",
        ]
    )
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(rows) + "\n", encoding="utf-8")


def run_safety_calibration(
    *,
    global_seed: int = 42,
    source_archive: Path = benchmark.SOURCE_ARCHIVE,
    qualification_profile: Path = benchmark.QUALIFICATION_PROFILE,
) -> dict[str, Any]:
    if FRESH_TEST_PATH.exists():
        raise FileExistsError(
            "A fresh-test file exists without a qualified fresh source; remove or "
            "qualify it before running Phase 6B.1."
        )

    frozen_before = hash_tree(PHASE6B_ARTIFACT_ROOT)
    protected_evaluation_before = protected_phase6b_evaluation_hashes()
    runtime_before = hash_tree(RUNTIME_ARTIFACT_ROOT)
    if not frozen_before:
        raise FileNotFoundError("Frozen Phase 6B artifacts are required.")
    profile = json.loads(qualification_profile.read_text(encoding="utf-8"))
    primary = [
        item
        for item in benchmark.environment_manifest(profile)
        if item["benchmark_role"] == benchmark.PRIMARY_ROLE
    ]
    if len(primary) != 9:
        raise ValueError("Exactly nine qualified primary environments are expected.")

    all_results: list[dict[str, Any]] = []
    all_diagnostics: list[dict[str, Any]] = []
    safety_artifacts: dict[str, dict[str, Any]] = {}
    with ZipFile(source_archive) as archive:
        for manifest in primary:
            raw = archive.read(manifest["source_file"])
            results, diagnostics, artifact = _evaluate_environment(
                raw,
                manifest,
                global_seed=global_seed,
                frozen_hashes=frozen_before,
            )
            all_results.extend(results)
            all_diagnostics.extend(diagnostics)
            safety_artifacts[manifest["environment_id"]] = artifact

    selected_method, selection_reason = select_safety_method(
        all_results, expected_environment_count=len(primary)
    )
    results_frame = pd.DataFrame(all_results).sort_values(
        ["environment_id", "method_id"]
    )
    diagnostics_frame = pd.DataFrame(all_diagnostics).sort_values(
        [
            "environment_id",
            "method_id",
            "diagnostic_dimension",
            "diagnostic_group",
        ]
    )
    method_summary = _macro_method_summary(results_frame)
    selected_diagnostics = _selected_diagnostic_summary(
        diagnostics_frame, selected_method
    )
    selected_summary = method_summary[selected_method]
    calibration_gate_diagnostic = bool(
        selected_summary["minimum_environment_upper_coverage_rate"]
        >= SAFETY_GATE_MINIMUM_COVERAGE
    )
    final_decision = (
        "METHOD_PROMISING_BUT_NOT_CONFIRMATORY"
        if calibration_gate_diagnostic
        else "DO_NOT_PROCEED"
    )

    SAFETY_ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
    for environment, artifact in safety_artifacts.items():
        _write_json(
            SAFETY_ARTIFACT_ROOT / environment / "safety_calibration.json",
            artifact,
        )
    EVALUATION_ROOT.mkdir(parents=True, exist_ok=True)
    results_frame.to_csv(RESULTS_PATH, index=False)
    diagnostics_frame.to_csv(DIAGNOSTICS_PATH, index=False)

    frozen_after = hash_tree(PHASE6B_ARTIFACT_ROOT)
    protected_evaluation_after = protected_phase6b_evaluation_hashes()
    runtime_after = hash_tree(RUNTIME_ARTIFACT_ROOT)
    if frozen_after != frozen_before:
        raise AssertionError("A frozen Phase 6B artifact changed during Phase 6B.1.")
    if runtime_after != runtime_before:
        raise AssertionError("A runtime ML artifact changed during Phase 6B.1.")
    if protected_evaluation_after != protected_evaluation_before:
        raise AssertionError("A protected Phase 6B evaluation file changed.")

    model_hashes = {
        environment: {
            "model_sha256": frozen_before[f"{environment}/model.joblib"],
            "preprocessing_sha256": frozen_before[
                f"{environment}/preprocessing.joblib"
            ],
        }
        for environment in sorted(safety_artifacts)
    }
    summary = {
        "schema_version": "tremblet-safety-summary-v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "phase": "PHASE_6B_1_SAFETY_ORIENTED_UNCERTAINTY_RECOVERY",
        "dataset_doi": benchmark.DATASET_DOI,
        "source_archive": source_archive.as_posix(),
        "source_archive_sha256": file_sha256(source_archive),
        "target_name": benchmark.TARGET_NAME,
        "target_unit": benchmark.TARGET_UNIT,
        "target_optimality_claim": "solver-found; global optimality is not asserted",
        "global_random_seed": global_seed,
        "point_model_status": "FROZEN_PHASE6B_TRAIN_ONLY",
        "frozen_primary_model_hashes_before_start": model_hashes,
        "frozen_phase6b_artifact_file_count": len(frozen_before),
        "frozen_phase6b_artifacts_unchanged": frozen_after == frozen_before,
        "protected_phase6b_evaluation_file_count": len(
            protected_evaluation_before
        ),
        "protected_phase6b_evaluation_files_unchanged": (
            protected_evaluation_after == protected_evaluation_before
        ),
        "runtime_artifact_hashes_before": runtime_before,
        "runtime_artifact_hashes_after": runtime_after,
        "runtime_artifacts_unchanged": runtime_after == runtime_before,
        "declared_methods": [method.__dict__ for method in safety_methods()],
        "selected_method_id": selected_method,
        "selection_reason": selection_reason,
        "method_comparison": method_summary,
        "calibration_protocol": {
            "evidence_role": EVIDENCE_ROLE,
            "fold_count": CALIBRATION_CROSSFIT_FOLDS,
            "point_predictions": "frozen TRAIN-only model",
            "method_diagnostic": (
                "five-fold held-out cross-fit entirely inside CALIBRATION"
            ),
            "stored_quantile": "selected method fitted on all CALIBRATION residuals",
            "train_labels_accessed": False,
            "old_final_test_features_accessed": False,
            "old_final_test_labels_accessed": False,
            "old_final_test_status": OLD_FINAL_TEST_STATUS,
            "old_final_test_use": "NONE",
        },
        "conditional_diagnostics": {
            "status": "DIAGNOSTIC_NOT_GUARANTEE",
            "groups": [
                "LOW_LOT_LOAD",
                "MEDIUM_LOT_LOAD",
                "HIGH_LOT_LOAD",
                "EDGE_SUPPORT",
                "NORMAL_SUPPORT",
            ],
            "threshold_source": "TRAIN features only",
            "results_file": DIAGNOSTICS_PATH.as_posix(),
            "selected_method_summary": selected_diagnostics,
        },
        "fresh_evidence": _fresh_evidence_audit(),
        "confirmatory_evaluation": None,
        "safety_gate": {
            "minimum_conservative_coverage_required": (
                SAFETY_GATE_MINIMUM_COVERAGE
            ),
            "selected_method_calibration_diagnostic_minimum_coverage": (
                selected_summary["minimum_environment_upper_coverage_rate"]
            ),
            "calibration_diagnostic_meets_numeric_threshold": (
                calibration_gate_diagnostic
            ),
            "fresh_blind_confirmatory_holdout_available": False,
            "gate_pass": False,
            "gate_pass_reason": (
                "PASS requires a fresh blind confirmatory holdout with matching label "
                "semantics; calibration-only evidence cannot pass the gate."
            ),
        },
        "final_decision": final_decision,
        "authorization_status": AUTHORIZATION_STATUS,
        "authorized_for_runtime_promise": False,
        "runtime_integration_performed": False,
        "results_file": RESULTS_PATH.as_posix(),
        "diagnostics_file": DIAGNOSTICS_PATH.as_posix(),
        "safety_artifact_root": SAFETY_ARTIFACT_ROOT.as_posix(),
        "fresh_test_file_created": False,
        "reproduction_command": EXACT_COMMAND,
        "offline_only": True,
    }
    _write_json(SUMMARY_PATH, summary)
    _write_report(summary, results_frame)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run isolated safety calibration for frozen Tremblet models."
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--archive", type=Path, default=benchmark.SOURCE_ARCHIVE)
    parser.add_argument(
        "--qualification-profile",
        type=Path,
        default=benchmark.QUALIFICATION_PROFILE,
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = run_safety_calibration(
        global_seed=args.seed,
        source_archive=args.archive,
        qualification_profile=args.qualification_profile,
    )
    print(
        json.dumps(
            {
                "selected_method": summary["selected_method_id"],
                "fresh_evidence": summary["fresh_evidence"]["status"],
                "final_decision": summary["final_decision"],
                "summary": SUMMARY_PATH.as_posix(),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
