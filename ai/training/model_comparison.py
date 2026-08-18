"""Reproducible temporal comparison for processing-time regression candidates."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import importlib.metadata
import importlib.util
import json
from math import ceil, sqrt
from pathlib import Path
import platform
import subprocess
from time import perf_counter
from typing import Any

import joblib
import pandas as pd
from sklearn.base import RegressorMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ai.features.processing_time import (
    CATEGORICAL_FEATURES,
    FEATURE_COLUMNS,
    NUMERIC_FEATURES,
    TARGET_COLUMN,
    analyze_leakage,
    feature_schema,
)
from ai.preprocessing.ingestion import read_operational_file

MODEL_SELECTION_ORDER: dict[str, int] = {
    "global_mean": 0,
    "global_median": 1,
    "linear_regression": 2,
    "ridge": 3,
    "hist_gradient_boosting": 4,
    "random_forest": 5,
}


@dataclass(frozen=True)
class ComparisonConfig:
    random_seed: int = 42
    temporal_test_fraction: float = 0.25
    minimum_training_rows: int = 4
    minimum_holdout_rows: int = 2
    data_classification: str = "UNCLASSIFIED"
    automatic_commitment_allowed: bool = False
    authorization_reason: str = (
        "The model artifact has not been explicitly approved for automatic commitments."
    )
    dataset_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class TemporalSplit:
    split_column: str
    train_indices: tuple[int, ...]
    holdout_indices: tuple[int, ...]
    train_order_ids: tuple[str, ...]
    holdout_order_ids: tuple[str, ...]
    train_max_date: str
    holdout_min_date: str


@dataclass(frozen=True)
class ComparisonSummary:
    selected_model: str
    results: list[dict[str, Any]]
    split: dict[str, Any]
    artifact_directory: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_model_comparison(
    dataset_path: Path,
    artifact_directory: Path,
    *,
    config: ComparisonConfig | None = None,
) -> ComparisonSummary:
    """Audit, compare every required candidate, select, refit, and persist artifacts."""

    resolved_config = config or ComparisonConfig()
    if not 0 < resolved_config.temporal_test_fraction < 1:
        raise ValueError("temporal_test_fraction must be between zero and one.")
    training_code_git_commit = _git_output("rev-parse", "HEAD")
    working_tree_dirty_at_start = bool(_git_output("status", "--porcelain"))

    ingestion = read_operational_file(dataset_path.name, dataset_path.read_bytes())
    history = ingestion.frame.loc[
        ingestion.frame["status"].eq("completed")
        & ingestion.frame[TARGET_COLUMN].notna()
    ].copy()
    minimum_rows = (
        resolved_config.minimum_training_rows + resolved_config.minimum_holdout_rows
    )
    if len(history) < minimum_rows:
        raise ValueError(
            f"At least {minimum_rows} completed jobs with processing time are required; found {len(history)}."
        )

    leakage = analyze_leakage(history)
    if not leakage.passed:
        raise ValueError("Leakage analysis failed; model fitting was not started.")

    history, split = temporal_holdout_split(history, resolved_config)
    train = history.loc[list(split.train_indices)]
    holdout = history.loc[list(split.holdout_indices)]
    x_train = train.loc[:, FEATURE_COLUMNS]
    y_train = train[TARGET_COLUMN].astype(float)
    x_holdout = holdout.loc[:, FEATURE_COLUMNS]
    y_holdout = holdout[TARGET_COLUMN].astype(float)

    candidates = candidate_estimators(resolved_config.random_seed)
    results: list[dict[str, Any]] = []
    raw_metrics: dict[str, tuple[float, float]] = {}

    for name, estimator in candidates.items():
        pipeline = Pipeline(
            steps=[
                ("preprocessor", build_preprocessor()),
                ("estimator", clone(estimator)),
            ]
        )
        fit_started = perf_counter()
        pipeline.fit(x_train, y_train)
        training_time_ms = (perf_counter() - fit_started) * 1000
        inference_started = perf_counter()
        predictions = pipeline.predict(x_holdout)
        inference_time_ms = (perf_counter() - inference_started) * 1000
        mae = float(mean_absolute_error(y_holdout, predictions))
        rmse = float(sqrt(mean_squared_error(y_holdout, predictions)))
        raw_metrics[name] = (mae, rmse)
        results.append(
            {
                "model": name,
                "mae": round(mae, 6),
                "rmse": round(rmse, 6),
                "training_time_ms": round(training_time_ms, 3),
                "holdout_inference_time_ms": round(inference_time_ms, 3),
                "train_rows": len(train),
                "holdout_rows": len(holdout),
            }
        )

    selected_name = min(
        candidates,
        key=lambda name: (
            raw_metrics[name][0],
            raw_metrics[name][1],
            MODEL_SELECTION_ORDER[name],
        ),
    )

    full_x = history.loc[:, FEATURE_COLUMNS]
    full_y = history[TARGET_COLUMN].astype(float)
    selected_pipeline = Pipeline(
        steps=[
            ("preprocessor", build_preprocessor()),
            ("estimator", clone(candidates[selected_name])),
        ]
    )
    selected_pipeline.fit(full_x, full_y)

    artifact_directory.mkdir(parents=True, exist_ok=True)
    results_frame = pd.DataFrame(results).sort_values(
        ["mae", "rmse", "model"], kind="stable"
    )
    results_frame.to_csv(artifact_directory / "model_comparison.csv", index=False)
    _write_json(artifact_directory / "leakage_analysis.json", leakage.as_dict())
    _write_json(artifact_directory / "feature_schema.json", feature_schema())
    joblib.dump(selected_pipeline.named_steps["estimator"], artifact_directory / "best_model.joblib")
    joblib.dump(
        selected_pipeline.named_steps["preprocessor"],
        artifact_directory / "preprocessing.joblib",
    )
    joblib.dump(selected_pipeline, artifact_directory / "inference_pipeline.joblib")

    metadata = _reproducibility_metadata(
        dataset_path=dataset_path,
        history=history,
        split=split,
        config=resolved_config,
        candidates=candidates,
        selected_model=selected_name,
        raw_metrics=raw_metrics,
        training_code_git_commit=training_code_git_commit,
        working_tree_dirty_at_start=working_tree_dirty_at_start,
    )
    _write_json(artifact_directory / "reproducibility_metadata.json", metadata)
    return ComparisonSummary(
        selected_model=selected_name,
        results=results_frame.to_dict(orient="records"),
        split=asdict(split),
        artifact_directory=str(artifact_directory),
    )


def temporal_holdout_split(
    history: pd.DataFrame,
    config: ComparisonConfig,
) -> tuple[pd.DataFrame, TemporalSplit]:
    """Create a chronological holdout without splitting jobs from the same date."""

    split_column = "release_date" if history["release_date"].notna().all() else "due_date"
    ordered = history.copy()
    ordered[split_column] = pd.to_datetime(ordered[split_column], errors="raise")
    ordered = ordered.sort_values(
        [split_column, "due_date", "order_id"], kind="stable"
    ).reset_index(drop=True)
    unique_dates = list(ordered[split_column].drop_duplicates().sort_values())
    candidates: list[tuple[float, pd.Timestamp]] = []
    desired_holdout = max(
        config.minimum_holdout_rows,
        ceil(len(ordered) * config.temporal_test_fraction),
    )
    for cutoff in unique_dates[1:]:
        train_rows = int(ordered[split_column].lt(cutoff).sum())
        holdout_rows = len(ordered) - train_rows
        if (
            train_rows >= config.minimum_training_rows
            and holdout_rows >= config.minimum_holdout_rows
        ):
            candidates.append((abs(holdout_rows - desired_holdout), cutoff))
    if not candidates:
        raise ValueError(
            "The chronological data cannot form the configured training and holdout sizes without splitting a date group."
        )

    _, cutoff = min(candidates, key=lambda item: (item[0], item[1]))
    train_mask = ordered[split_column].lt(cutoff)
    train = ordered.loc[train_mask]
    holdout = ordered.loc[~train_mask]
    split = TemporalSplit(
        split_column=split_column,
        train_indices=tuple(int(index) for index in train.index),
        holdout_indices=tuple(int(index) for index in holdout.index),
        train_order_ids=tuple(train["order_id"].astype(str)),
        holdout_order_ids=tuple(holdout["order_id"].astype(str)),
        train_max_date=train[split_column].max().date().isoformat(),
        holdout_min_date=holdout[split_column].min().date().isoformat(),
    )
    return ordered, split


def build_preprocessor() -> ColumnTransformer:
    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical_pipeline = Pipeline(
        steps=[
            (
                "one_hot",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
            )
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("numeric", numeric_pipeline, list(NUMERIC_FEATURES)),
            ("categorical", categorical_pipeline, list(CATEGORICAL_FEATURES)),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )


def candidate_estimators(random_seed: int) -> dict[str, RegressorMixin]:
    """Return every required candidate before any result is known."""

    return {
        "global_mean": DummyRegressor(strategy="mean"),
        "global_median": DummyRegressor(strategy="median"),
        "linear_regression": LinearRegression(),
        "ridge": Ridge(alpha=1.0),
        "random_forest": RandomForestRegressor(
            n_estimators=200,
            max_depth=None,
            min_samples_leaf=1,
            random_state=random_seed,
            n_jobs=1,
        ),
        "hist_gradient_boosting": HistGradientBoostingRegressor(
            learning_rate=0.1,
            max_iter=100,
            max_depth=3,
            min_samples_leaf=2,
            random_state=random_seed,
        ),
    }


def _reproducibility_metadata(
    *,
    dataset_path: Path,
    history: pd.DataFrame,
    split: TemporalSplit,
    config: ComparisonConfig,
    candidates: dict[str, RegressorMixin],
    selected_model: str,
    raw_metrics: dict[str, tuple[float, float]],
    training_code_git_commit: str,
    working_tree_dirty_at_start: bool,
) -> dict[str, Any]:
    optional_candidates = {}
    for dependency in ("xgboost", "catboost"):
        installed = importlib.util.find_spec(dependency) is not None
        optional_candidates[dependency] = {
            "installed": installed,
            "included": False,
            "reason": (
                f"Not justified for a {len(history)}-row dataset; complexity would not provide credible evidence."
                if installed
                else "Dependency is not installed, and the dataset is too small to justify adding it."
            ),
        }

    return {
        "run_generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_classification": config.data_classification,
        "dataset_path": dataset_path.as_posix(),
        "dataset_sha256": sha256(dataset_path.read_bytes()).hexdigest(),
        "eligible_completed_rows": len(history),
        "random_seed": config.random_seed,
        "split_strategy": {
            "type": "chronological_holdout",
            "test_fraction_target": config.temporal_test_fraction,
            **asdict(split),
            "leakage_rule": "All holdout release dates are strictly later than all training release dates.",
        },
        "selection_policy": (
            "Evaluate all required candidates, then minimize holdout MAE; break ties by RMSE, "
            "then the documented simplicity order."
        ),
        "selection_metric": "mae",
        "selected_model": selected_model,
        "model_version": (
            f"{selected_model}:{sha256(dataset_path.read_bytes()).hexdigest()[:12]}"
        ),
        "decision_policy": {
            "automatic_commitment_allowed": config.automatic_commitment_allowed,
            "authorization_reason": config.authorization_reason,
        },
        "selected_holdout_mae": raw_metrics[selected_model][0],
        "selected_holdout_rmse": raw_metrics[selected_model][1],
        "artifact_refit_policy": "Selected estimator and preprocessing are refit on all eligible rows after comparison.",
        "candidate_hyperparameters": {
            name: estimator.get_params(deep=False) for name, estimator in candidates.items()
        },
        "optional_candidates": optional_candidates,
        "software": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "numpy": importlib.metadata.version("numpy"),
            "pandas": importlib.metadata.version("pandas"),
            "scikit_learn": importlib.metadata.version("scikit-learn"),
            "joblib": importlib.metadata.version("joblib"),
        },
        "training_code_git_commit": training_code_git_commit,
        "working_tree_dirty_at_start": working_tree_dirty_at_start,
        "limitations": [
            f"Only {len(history)} eligible completed jobs are available.",
            (
                f"The {len(split.holdout_indices)}-row holdout is used for model selection, "
                "so no untouched final test set remains."
            ),
            *config.dataset_notes,
            *(
                []
                if config.automatic_commitment_allowed
                else [config.authorization_reason]
            ),
        ],
    }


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


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(payload, indent=2, default=str) + "\n")
