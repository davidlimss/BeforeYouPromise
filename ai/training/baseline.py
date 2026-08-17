"""Transparent processing-time baselines and temporal evaluation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import sqrt
from typing import Any, Literal

import numpy as np
import pandas as pd

BaselineStrategy = Literal[
    "global_mean", "global_median", "product_family_mean", "product_family_median"
]


@dataclass(frozen=True)
class BaselinePrediction:
    processing_time_hours: float
    strategy: str
    comparable_jobs: int
    used_global_fallback: bool


class ProcessingTimeBaseline:
    """Mean/median estimator that remains inspectable and deterministic."""

    def __init__(self) -> None:
        self.global_mean: float | None = None
        self.global_median: float | None = None
        self.family_mean: dict[str, float] = {}
        self.family_median: dict[str, float] = {}
        self.family_count: dict[str, int] = {}

    def fit(self, frame: pd.DataFrame) -> "ProcessingTimeBaseline":
        valid = frame.loc[frame["processing_time"].notna()].copy()
        valid = valid.loc[pd.to_numeric(valid["processing_time"], errors="coerce").gt(0)]
        if valid.empty:
            raise ValueError("No positive historical processing times are available for the baseline.")

        valid["processing_time"] = valid["processing_time"].astype(float)
        valid["product_family"] = valid["product_family"].astype(str)
        grouped = valid.groupby("product_family")["processing_time"]
        self.global_mean = float(valid["processing_time"].mean())
        self.global_median = float(valid["processing_time"].median())
        self.family_mean = grouped.mean().astype(float).to_dict()
        self.family_median = grouped.median().astype(float).to_dict()
        self.family_count = grouped.count().astype(int).to_dict()
        return self

    def predict(
        self,
        product_family: str,
        strategy: BaselineStrategy = "product_family_median",
    ) -> BaselinePrediction:
        if self.global_median is None or self.global_mean is None:
            raise RuntimeError("Fit the baseline before prediction.")

        family = str(product_family)
        if strategy == "global_mean":
            value = self.global_mean
            fallback = False
            count = sum(self.family_count.values())
        elif strategy == "global_median":
            value = self.global_median
            fallback = False
            count = sum(self.family_count.values())
        elif strategy == "product_family_mean":
            value = self.family_mean.get(family, self.global_mean)
            fallback = family not in self.family_mean
            count = self.family_count.get(family, 0)
        else:
            value = self.family_median.get(family, self.global_median)
            fallback = family not in self.family_median
            count = self.family_count.get(family, 0)

        return BaselinePrediction(
            processing_time_hours=round(float(value), 4),
            strategy=strategy,
            comparable_jobs=count,
            used_global_fallback=fallback,
        )


def evaluate_baselines(
    frame: pd.DataFrame,
    *,
    temporal_test_fraction: float = 0.25,
) -> dict[str, Any]:
    """Evaluate four prescribed baselines on a chronological holdout."""

    if not 0 < temporal_test_fraction < 1:
        raise ValueError("temporal_test_fraction must be between zero and one.")

    history = frame.loc[frame["processing_time"].notna()].copy()
    history = history.loc[pd.to_numeric(history["processing_time"], errors="coerce").gt(0)]
    if len(history) < 4:
        raise ValueError("At least four historical rows are required for baseline evaluation.")

    split_key = "release_date" if history["release_date"].notna().any() else "due_date"
    history[split_key] = pd.to_datetime(history[split_key], errors="coerce")
    history = history.sort_values([split_key, "order_id"], kind="stable")
    test_rows = max(1, int(np.ceil(len(history) * temporal_test_fraction)))
    train = history.iloc[:-test_rows]
    test = history.iloc[-test_rows:]
    if train.empty:
        raise ValueError("The temporal split left no training rows.")

    results: dict[str, dict[str, float]] = {}
    for strategy in (
        "global_mean",
        "global_median",
        "product_family_mean",
        "product_family_median",
    ):
        model = ProcessingTimeBaseline().fit(train)
        predictions = np.array(
            [model.predict(family, strategy=strategy).processing_time_hours for family in test["product_family"]]
        )
        actual = test["processing_time"].astype(float).to_numpy()
        errors = predictions - actual
        results[strategy] = {
            "mae": round(float(np.abs(errors).mean()), 4),
            "rmse": round(float(sqrt(np.square(errors).mean())), 4),
        }

    return {
        "split_strategy": f"chronological_by_{split_key}",
        "temporal_test_fraction": temporal_test_fraction,
        "train_rows": len(train),
        "test_rows": len(test),
        "features": ["product_family"],
        "target": "processing_time",
        "results": results,
        "note": "Metrics describe the explicitly simulated demo dataset only.",
    }
