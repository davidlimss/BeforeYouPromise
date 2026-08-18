"""Leakage-safe feature contract for processing-time regression."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

TARGET_COLUMN = "processing_time"
NUMERIC_FEATURES: tuple[str, ...] = ("quantity",)
CATEGORICAL_FEATURES: tuple[str, ...] = ("product_family", "workcenter")
FEATURE_COLUMNS: tuple[str, ...] = (*NUMERIC_FEATURES, *CATEGORICAL_FEATURES)

EXCLUDED_COLUMNS: dict[str, str] = {
    "order_id": "Identifier with no stable predictive meaning and high memorization risk.",
    "processing_time": "Prediction target; including it would be direct target leakage.",
    "release_date": "Temporal split key; excluded to prevent time-position leakage.",
    "due_date": "Commercial commitment that may encode planning decisions rather than intrinsic duration.",
    "status": "Training eligibility field and constant for completed-job training rows.",
    "setup_family": "Excluded from the baseline feature contract; duplication is audited per dataset.",
    "priority": "Excluded from the baseline feature contract; variation is audited per dataset.",
}


@dataclass(frozen=True)
class LeakageAnalysis:
    target: str
    selected_features: list[str]
    excluded_columns: dict[str, str]
    future_outcome_candidates: list[str]
    constant_columns: list[str]
    duplicate_feature_pairs: list[list[str]]
    passed: bool
    notes: list[str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def analyze_leakage(frame: pd.DataFrame) -> LeakageAnalysis:
    """Inspect the canonical training frame before any estimator is fitted."""

    missing = sorted(set((*FEATURE_COLUMNS, TARGET_COLUMN)) - set(frame.columns))
    if missing:
        raise ValueError(f"Training data is missing required columns: {', '.join(missing)}.")

    outcome_terms = ("actual_completion", "completion_date", "tardiness", "late", "actual_duration")
    future_outcomes = sorted(
        column
        for column in frame.columns
        if column != TARGET_COLUMN
        and any(term in column.casefold() for term in outcome_terms)
    )
    constant_columns = sorted(
        column for column in frame.columns if frame[column].nunique(dropna=False) <= 1
    )
    duplicate_pairs: list[list[str]] = []
    columns = list(frame.columns)
    for left_index, left in enumerate(columns):
        for right in columns[left_index + 1 :]:
            if frame[left].astype("string").equals(frame[right].astype("string")):
                duplicate_pairs.append([left, right])

    selected_has_target = TARGET_COLUMN in FEATURE_COLUMNS
    passed = not missing and not future_outcomes and not selected_has_target
    notes = [
        "Only fields available before production starts are selected.",
        "Dates are retained for chronological splitting but excluded from model features.",
        (
            f"Leakage findings describe the supplied {len(frame)}-row training dataset; "
            "they do not establish generalization to other populations."
        ),
    ]
    return LeakageAnalysis(
        target=TARGET_COLUMN,
        selected_features=list(FEATURE_COLUMNS),
        excluded_columns=EXCLUDED_COLUMNS,
        future_outcome_candidates=future_outcomes,
        constant_columns=constant_columns,
        duplicate_feature_pairs=duplicate_pairs,
        passed=passed,
        notes=notes,
    )


def feature_schema() -> dict[str, Any]:
    return {
        "schema_version": "processing-time-features-v1",
        "target": TARGET_COLUMN,
        "numeric_features": list(NUMERIC_FEATURES),
        "categorical_features": list(CATEGORICAL_FEATURES),
        "feature_order": list(FEATURE_COLUMNS),
        "excluded_columns": EXCLUDED_COLUMNS,
        "input_rules": {
            "quantity": "positive number",
            "product_family": "non-empty text; unseen values encoded as all-zero category",
            "workcenter": "non-empty text; unseen values encoded as all-zero category",
        },
        "output": {
            "name": "predicted_processing_time",
            "unit": "production hours",
        },
    }
