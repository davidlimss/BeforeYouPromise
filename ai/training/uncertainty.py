"""Calibrate finite-sample uncertainty around the selected processing-time model."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import subprocess
from typing import Any, Sequence

import pandas as pd
from sklearn.base import clone
from sklearn.pipeline import Pipeline

from ai.features.processing_time import CATEGORICAL_FEATURES, FEATURE_COLUMNS, TARGET_COLUMN
from ai.preprocessing.ingestion import read_operational_file
from ai.training.model_comparison import build_preprocessor, candidate_estimators


@dataclass(frozen=True)
class UncertaintyConfig:
    """Explicit calibration and confidence-policy parameters."""

    nominal_coverage: float = 0.80
    minimum_calibration_rows: int = 6
    minimum_comparable_rows: int = 4
    strong_ood_iqr_multiplier: float = 3.0
    maximum_relative_interval_width: float = 0.50
    high_confidence_minimum_calibration_rows: int = 30
    high_confidence_minimum_comparable_rows: int = 10
    automatic_commitment_allowed: bool = False
    authorization_reason: str = (
        "The uncertainty artifact has not been explicitly approved for automatic commitments."
    )
    calibration_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CalibrationSummary:
    method: str
    nominal_coverage: float
    calibration_rows: int
    global_interval_radius: float
    artifact_path: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def calibrate_uncertainty(
    dataset_path: Path,
    artifact_directory: Path,
    *,
    config: UncertaintyConfig | None = None,
) -> CalibrationSummary:
    """Create leave-one-out residual calibration without replacing the Phase 2 model."""

    resolved_config = config or UncertaintyConfig()
    _validate_config(resolved_config)
    metadata_path = artifact_directory / "reproducibility_metadata.json"
    if not metadata_path.exists():
        raise FileNotFoundError(
            "Phase 2 reproducibility_metadata.json is required before calibration."
        )
    metadata = _read_json(metadata_path)
    dataset_hash = sha256(dataset_path.read_bytes()).hexdigest()
    if dataset_hash != metadata.get("dataset_sha256"):
        raise ValueError(
            "Calibration dataset does not match the dataset recorded by the Phase 2 artifact."
        )

    ingestion = read_operational_file(dataset_path.name, dataset_path.read_bytes())
    history = ingestion.frame.loc[
        ingestion.frame["status"].eq("completed")
        & ingestion.frame[TARGET_COLUMN].notna()
    ].reset_index(drop=True)
    if len(history) < resolved_config.minimum_calibration_rows:
        raise ValueError(
            "At least "
            f"{resolved_config.minimum_calibration_rows} eligible rows are required for "
            f"uncertainty calibration; found {len(history)}."
        )

    selected_model = str(metadata["selected_model"])
    estimators = candidate_estimators(int(metadata["random_seed"]))
    if selected_model not in estimators:
        raise ValueError(
            f"Selected model {selected_model!r} is not supported by the calibration pipeline."
        )

    residual_records: list[dict[str, Any]] = []
    for holdout_index in history.index:
        training = history.drop(index=holdout_index)
        holdout = history.loc[[holdout_index]]
        pipeline = Pipeline(
            steps=[
                ("preprocessor", build_preprocessor()),
                ("estimator", clone(estimators[selected_model])),
            ]
        )
        pipeline.fit(
            training.loc[:, FEATURE_COLUMNS],
            training[TARGET_COLUMN].astype(float),
        )
        predicted = float(pipeline.predict(holdout.loc[:, FEATURE_COLUMNS])[0])
        actual = float(holdout.iloc[0][TARGET_COLUMN])
        residual_records.append(
            {
                "order_id": str(holdout.iloc[0]["order_id"]),
                "quantity": float(holdout.iloc[0]["quantity"]),
                "product_family": str(holdout.iloc[0]["product_family"]),
                "workcenter": str(holdout.iloc[0]["workcenter"]),
                "actual_processing_time": actual,
                "loo_predicted_processing_time": predicted,
                "absolute_residual": abs(actual - predicted),
            }
        )

    global_radius, global_rank = _finite_sample_quantile(
        [record["absolute_residual"] for record in residual_records],
        resolved_config.nominal_coverage,
    )
    groups = _comparable_groups(history, residual_records, resolved_config)
    known_categories = {
        feature: sorted(history[feature].astype(str).unique().tolist())
        for feature in CATEGORICAL_FEATURES
    }
    phase2_metadata_hash = sha256(metadata_path.read_bytes()).hexdigest()
    payload = {
        "schema_version": "processing-time-uncertainty-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "leave_one_out_absolute_residual_interval",
        "nominal_coverage": resolved_config.nominal_coverage,
        "coverage_statement": (
            "Empirical finite-sample interval only. Formal marginal coverage is not claimed "
            "because model selection and uncertainty calibration use overlapping history."
        ),
        "selected_model": selected_model,
        "dataset_sha256": dataset_hash,
        "phase2_metadata_sha256": phase2_metadata_hash,
        "calibration_rows": len(history),
        "finite_sample_rank": global_rank,
        "global_interval_radius": global_radius,
        "known_categories": known_categories,
        "numeric_reference": {
            "quantity": _numeric_reference(
                history["quantity"], resolved_config.strong_ood_iqr_multiplier
            )
        },
        "comparable_groups": groups,
        "residual_records": residual_records,
        "guardrail_policy": {
            "minimum_comparable_rows": resolved_config.minimum_comparable_rows,
            "strong_ood_iqr_multiplier": resolved_config.strong_ood_iqr_multiplier,
            "maximum_relative_interval_width": (
                resolved_config.maximum_relative_interval_width
            ),
            "high_confidence_minimum_calibration_rows": (
                resolved_config.high_confidence_minimum_calibration_rows
            ),
            "high_confidence_minimum_comparable_rows": (
                resolved_config.high_confidence_minimum_comparable_rows
            ),
            "low_confidence_fallback": (
                "Require manual review and expose the interval upper bound as the "
                "conservative processing-time fallback."
            ),
        },
        "decision_policy": {
            "automatic_commitment_allowed": (
                resolved_config.automatic_commitment_allowed
            ),
            "authorization_reason": resolved_config.authorization_reason,
        },
        "training_code_git_commit": _git_output("rev-parse", "HEAD"),
        "working_tree_dirty_at_start": bool(_git_output("status", "--porcelain")),
        "limitations": [
            f"Calibration contains {len(history)} eligible jobs.",
            "Leave-one-out residual intervals do not model heteroscedasticity reliably at this sample size.",
            "Categorical comparability requires an exact product-family/workcenter pair.",
            *resolved_config.calibration_notes,
            *(
                []
                if resolved_config.automatic_commitment_allowed
                else [resolved_config.authorization_reason]
            ),
        ],
    }
    artifact_path = artifact_directory / "uncertainty_calibration.json"
    _write_json(artifact_path, payload)
    return CalibrationSummary(
        method=str(payload["method"]),
        nominal_coverage=resolved_config.nominal_coverage,
        calibration_rows=len(history),
        global_interval_radius=global_radius,
        artifact_path=str(artifact_path),
    )


def _comparable_groups(
    history: pd.DataFrame,
    residual_records: list[dict[str, Any]],
    config: UncertaintyConfig,
) -> list[dict[str, Any]]:
    residual_frame = pd.DataFrame(residual_records)
    groups: list[dict[str, Any]] = []
    group_columns = list(CATEGORICAL_FEATURES)
    for category_values, group in history.groupby(group_columns, sort=True, dropna=False):
        values = category_values if isinstance(category_values, tuple) else (category_values,)
        categories = dict(zip(group_columns, (str(value) for value in values), strict=True))
        residual_mask = pd.Series(True, index=residual_frame.index)
        for feature, value in categories.items():
            residual_mask &= residual_frame[feature].eq(value)
        scores = residual_frame.loc[residual_mask, "absolute_residual"].tolist()
        if len(scores) >= config.minimum_comparable_rows:
            radius, rank = _finite_sample_quantile(scores, config.nominal_coverage)
            interval_source = "comparable_group"
        else:
            radius, rank = None, None
            interval_source = "global_fallback_required"
        groups.append(
            {
                "categories": categories,
                "row_count": len(group),
                "finite_sample_rank": rank,
                "interval_radius": radius,
                "interval_source": interval_source,
                "numeric_reference": {
                    "quantity": _numeric_reference(
                        group["quantity"], config.strong_ood_iqr_multiplier
                    )
                },
            }
        )
    return groups


def _numeric_reference(series: pd.Series, iqr_multiplier: float) -> dict[str, float]:
    numeric = series.astype(float)
    first_quartile = float(numeric.quantile(0.25))
    third_quartile = float(numeric.quantile(0.75))
    iqr = third_quartile - first_quartile
    if iqr == 0:
        fallback_scale = max(
            float(numeric.max() - numeric.min()),
            abs(float(numeric.median())) * 0.1,
            1.0,
        )
        lower_outer_fence = float(numeric.min()) - iqr_multiplier * fallback_scale
        upper_outer_fence = float(numeric.max()) + iqr_multiplier * fallback_scale
    else:
        lower_outer_fence = first_quartile - iqr_multiplier * iqr
        upper_outer_fence = third_quartile + iqr_multiplier * iqr
    return {
        "observed_min": float(numeric.min()),
        "observed_max": float(numeric.max()),
        "first_quartile": first_quartile,
        "third_quartile": third_quartile,
        "iqr": iqr,
        "strong_ood_lower_bound": max(0.0, lower_outer_fence),
        "strong_ood_upper_bound": upper_outer_fence,
    }


def _finite_sample_quantile(
    scores: Sequence[float],
    nominal_coverage: float,
) -> tuple[float, int]:
    if not scores:
        raise ValueError("At least one residual score is required.")
    rank = ceil((len(scores) + 1) * nominal_coverage)
    if rank > len(scores):
        raise ValueError(
            f"Nominal coverage {nominal_coverage:.3f} is too high for "
            f"{len(scores)} finite calibration scores."
        )
    ordered = sorted(float(score) for score in scores)
    return ordered[rank - 1], rank


def _validate_config(config: UncertaintyConfig) -> None:
    if not 0 < config.nominal_coverage < 1:
        raise ValueError("nominal_coverage must be between zero and one.")
    if config.minimum_calibration_rows < 2:
        raise ValueError("minimum_calibration_rows must be at least two.")
    if config.minimum_comparable_rows < 1:
        raise ValueError("minimum_comparable_rows must be positive.")
    minimum_comparable_rank = ceil(
        (config.minimum_comparable_rows + 1) * config.nominal_coverage
    )
    if minimum_comparable_rank > config.minimum_comparable_rows:
        raise ValueError(
            "minimum_comparable_rows is too small for the requested finite-sample coverage."
        )
    if config.strong_ood_iqr_multiplier <= 0:
        raise ValueError("strong_ood_iqr_multiplier must be positive.")
    if config.maximum_relative_interval_width <= 0:
        raise ValueError("maximum_relative_interval_width must be positive.")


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


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(payload, indent=2, default=str) + "\n")
