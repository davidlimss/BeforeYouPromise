"""Reproducible audit of canonical operational production data."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class DataAudit:
    source: str
    data_classification: str
    generated_at_utc: str
    shape: dict[str, int]
    dtypes: dict[str, str]
    missing_values: dict[str, dict[str, float | int]]
    duplicate_rows: int
    impossible_values: dict[str, int]
    target_distribution: dict[str, float | int | str | None]
    categorical_cardinality: dict[str, int]
    leakage_candidates: list[str]
    temporal_leakage_assessment: list[str]
    transformations: list[str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def audit_operational_data(
    frame: pd.DataFrame,
    *,
    source: str,
    data_classification: str,
    transformations: list[str] | None = None,
    ignored_columns: list[str] | None = None,
) -> DataAudit:
    """Inspect quality and leakage risks before any baseline is fitted."""

    row_count = len(frame)
    missing = {
        column: {
            "count": int(frame[column].isna().sum()),
            "percent": round(float(frame[column].isna().mean() * 100), 2) if row_count else 0.0,
        }
        for column in frame.columns
    }

    quantity = pd.to_numeric(frame.get("quantity"), errors="coerce")
    processing = pd.to_numeric(frame.get("processing_time"), errors="coerce")
    due = pd.to_datetime(frame.get("due_date"), errors="coerce")
    release = pd.to_datetime(frame.get("release_date"), errors="coerce")
    completed_mask = frame.get("status", pd.Series(index=frame.index, dtype="string")).eq(
        "completed"
    )
    target = processing.loc[completed_mask].dropna()

    impossible = {
        "quantity_non_positive": int(quantity.le(0).sum()),
        "processing_time_non_positive": int(processing.le(0).sum()),
        "due_before_release": int((due.notna() & release.notna() & due.lt(release)).sum()),
        "unparseable_due_date": int(due.isna().sum()),
    }
    distribution: dict[str, float | int | str | None] = {
        "scope": "completed_jobs",
        "count": int(target.count()),
        "mean": _round_or_none(target.mean()),
        "median": _round_or_none(target.median()),
        "standard_deviation": _round_or_none(target.std()),
        "minimum": _round_or_none(target.min()),
        "maximum": _round_or_none(target.max()),
    }

    categorical_columns = ["product_family", "workcenter", "status", "setup_family"]
    cardinality = {
        column: int(frame[column].nunique(dropna=True))
        for column in categorical_columns
        if column in frame.columns
    }
    leakage_terms = ("actual_completion", "completion_date", "late", "tardiness", "actual_duration")
    candidate_columns = [*frame.columns, *(ignored_columns or [])]
    leakage_candidates = sorted(
        {
            column
            for column in candidate_columns
            if any(term in column.casefold() for term in leakage_terms)
        }
    )
    temporal_notes = [
        "Rows represent jobs over time; random train/test splitting could leak later operating conditions.",
        "Use release_date as the preferred chronological split key, with due_date only as a documented fallback.",
        "processing_time is the prediction target and must never be included as an inference feature.",
    ]

    return DataAudit(
        source=source,
        data_classification=data_classification,
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        shape={"rows": row_count, "columns": len(frame.columns)},
        dtypes={column: str(dtype) for column, dtype in frame.dtypes.items()},
        missing_values=missing,
        duplicate_rows=int(frame.duplicated().sum()),
        impossible_values=impossible,
        target_distribution=distribution,
        categorical_cardinality=cardinality,
        leakage_candidates=leakage_candidates,
        temporal_leakage_assessment=temporal_notes,
        transformations=transformations or [],
    )


def _round_or_none(value: Any) -> float | None:
    if pd.isna(value):
        return None
    return round(float(value), 4)
