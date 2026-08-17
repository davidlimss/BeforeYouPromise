"""Parse, map, and validate operational CSV and Excel files."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import get_close_matches
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from ai.preprocessing.schema import (
    ACTIVE_STATUSES,
    ALIAS_TO_CANONICAL,
    CANONICAL_COLUMNS,
    CanonicalProductionRecord,
    REQUIRED_COLUMNS,
    STATUS_ALIASES,
    normalize_label,
)


@dataclass(frozen=True)
class ValidationIssue:
    """One stable, user-readable input issue."""

    code: str
    message: str
    column: str | None = None
    suggestion: str | None = None

    def as_dict(self) -> dict[str, str]:
        return {key: value for key, value in self.__dict__.items() if value is not None}


class DataValidationError(ValueError):
    """Validation error safe to expose through the API."""

    def __init__(self, message: str, issues: list[ValidationIssue] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.issues = issues or []


@dataclass
class IngestionResult:
    """Canonical frame plus the trace of mapping transformations."""

    frame: pd.DataFrame
    records: tuple[CanonicalProductionRecord, ...]
    mapping: dict[str, str]
    ignored_columns: list[str]
    transformations: list[str]


def read_operational_file(
    filename: str,
    content: bytes,
    explicit_mapping: Mapping[str, str] | None = None,
) -> IngestionResult:
    """Read a supported file and return a validated canonical dataframe."""

    if not content:
        raise DataValidationError("The uploaded file is empty.")

    suffix = Path(filename).suffix.casefold()
    try:
        if suffix == ".csv":
            raw = pd.read_csv(BytesIO(content), encoding="utf-8-sig")
        elif suffix == ".xlsx":
            raw = pd.read_excel(BytesIO(content), engine="openpyxl")
        else:
            raise DataValidationError(
                "Unsupported file type. Upload a .csv or .xlsx file."
            )
    except DataValidationError:
        raise
    except (ImportError, ValueError, OSError, UnicodeError) as exc:
        raise DataValidationError(
            "We could not read this spreadsheet. Check that the file is not corrupted and uses a supported format."
        ) from exc

    if raw.empty:
        raise DataValidationError("The spreadsheet contains column headers but no production rows.")
    return canonicalize_dataframe(raw, explicit_mapping=explicit_mapping)


def canonicalize_dataframe(
    raw: pd.DataFrame,
    explicit_mapping: Mapping[str, str] | None = None,
) -> IngestionResult:
    """Map company columns into the canonical schema and validate values."""

    original_columns = [str(column).strip() for column in raw.columns]
    if len(original_columns) != len(set(original_columns)):
        raise DataValidationError("The spreadsheet contains duplicate column names.")

    frame = raw.copy()
    frame.columns = original_columns
    mapping: dict[str, str] = {}
    issues: list[ValidationIssue] = []

    for source, target in (explicit_mapping or {}).items():
        source_name = str(source).strip()
        target_name = normalize_label(target).replace(" ", "_")
        if source_name not in frame.columns:
            issues.append(
                ValidationIssue(
                    code="MAPPING_SOURCE_NOT_FOUND",
                    column=source_name,
                    message=f"Mapped column '{source_name}' was not found in the spreadsheet.",
                )
            )
        elif target_name not in CANONICAL_COLUMNS:
            issues.append(
                ValidationIssue(
                    code="UNKNOWN_CANONICAL_COLUMN",
                    column=source_name,
                    message=f"'{target}' is not a supported canonical field.",
                )
            )
        else:
            mapping[source_name] = target_name

    for column in frame.columns:
        if column in mapping:
            continue
        canonical = ALIAS_TO_CANONICAL.get(normalize_label(column))
        if canonical:
            mapping[column] = canonical

    destinations: dict[str, list[str]] = {}
    for source, target in mapping.items():
        destinations.setdefault(target, []).append(source)
    for target, sources in destinations.items():
        if len(sources) > 1:
            issues.append(
                ValidationIssue(
                    code="AMBIGUOUS_COLUMN_MAPPING",
                    column=target,
                    message=f"Multiple columns map to '{target}': {', '.join(sources)}.",
                )
            )

    mapped_targets = set(mapping.values())
    for required in sorted(REQUIRED_COLUMNS - mapped_targets):
        suggestion = _suggest_source_column(required, original_columns)
        issues.append(
            ValidationIssue(
                code="MISSING_REQUIRED_COLUMN",
                column=required,
                message=f"Required field '{required}' was not found.",
                suggestion=(
                    f"Map '{suggestion}' to '{required}'." if suggestion is not None else None
                ),
            )
        )

    if issues:
        raise DataValidationError("Some spreadsheet columns need attention.", issues)

    canonical = frame[list(mapping)].rename(columns=mapping)
    for optional in CANONICAL_COLUMNS:
        if optional not in canonical.columns:
            canonical[optional] = pd.NA
    canonical = canonical[list(CANONICAL_COLUMNS)]

    value_issues = _coerce_and_validate_values(canonical)
    if value_issues:
        raise DataValidationError("Some production rows contain invalid values.", value_issues)

    ignored = [column for column in original_columns if column not in mapping]
    transformations = [
        "Trimmed spreadsheet column names.",
        "Mapped company columns to the canonical operational schema.",
        "Parsed quantity, processing time, and priority as numeric values.",
        "Parsed release and due dates without using future outcome fields.",
        "Normalized supported production status labels.",
    ]
    records = tuple(
        CanonicalProductionRecord.model_validate(
            {
                column: None if pd.isna(value) else value
                for column, value in row.items()
            }
        )
        for row in canonical.to_dict(orient="records")
    )
    return IngestionResult(canonical, records, mapping, ignored, transformations)


def _coerce_and_validate_values(frame: pd.DataFrame) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    for column in ("order_id", "product_family", "workcenter"):
        missing = frame[column].isna() | frame[column].astype(str).str.strip().eq("")
        if missing.any():
            issues.append(
                ValidationIssue(
                    code="MISSING_VALUE",
                    column=column,
                    message=f"'{column}' is blank in rows {_row_numbers(missing)}.",
                )
            )
        frame[column] = frame[column].astype("string").str.strip()

    duplicate_ids = frame["order_id"].duplicated(keep=False)
    if duplicate_ids.any():
        duplicate_values = sorted(frame.loc[duplicate_ids, "order_id"].astype(str).unique())
        issues.append(
            ValidationIssue(
                code="DUPLICATE_ORDER_ID",
                column="order_id",
                message=f"Order IDs must be unique. Duplicates: {', '.join(duplicate_values)}.",
            )
        )

    raw_quantity = frame["quantity"]
    frame["quantity"] = pd.to_numeric(raw_quantity, errors="coerce")
    invalid_quantity = frame["quantity"].isna() | frame["quantity"].le(0)
    if invalid_quantity.any():
        issues.append(
            ValidationIssue(
                code="INVALID_QUANTITY",
                column="quantity",
                message=f"Quantity must be greater than zero in rows {_row_numbers(invalid_quantity)}.",
            )
        )

    raw_processing = frame["processing_time"]
    frame["processing_time"] = pd.to_numeric(raw_processing, errors="coerce")
    invalid_processing = raw_processing.notna() & (
        frame["processing_time"].isna() | frame["processing_time"].le(0)
    )
    if invalid_processing.any():
        issues.append(
            ValidationIssue(
                code="INVALID_PROCESSING_TIME",
                column="processing_time",
                message=f"Processing time must be greater than zero in rows {_row_numbers(invalid_processing)}.",
            )
        )

    raw_priority = frame["priority"]
    parsed_priority = pd.to_numeric(raw_priority, errors="coerce")
    invalid_priority = raw_priority.notna() & (
        parsed_priority.isna() | parsed_priority.le(0) | parsed_priority.mod(1).ne(0)
    )
    frame["priority"] = parsed_priority.mask(invalid_priority).fillna(1).astype(int)
    if invalid_priority.any():
        issues.append(
            ValidationIssue(
                code="INVALID_PRIORITY",
                column="priority",
                message=f"Priority must be a positive integer in rows {_row_numbers(invalid_priority)}.",
            )
        )

    for column in ("due_date", "release_date"):
        raw_dates = frame[column]
        parsed = pd.to_datetime(raw_dates, errors="coerce")
        invalid = raw_dates.notna() & parsed.isna()
        if column == "due_date":
            invalid |= raw_dates.isna()
        if invalid.any():
            issues.append(
                ValidationIssue(
                    code="INVALID_DATE",
                    column=column,
                    message=f"'{column}' has invalid dates in rows {_row_numbers(invalid)}. Use YYYY-MM-DD where possible.",
                )
            )
        frame[column] = parsed.dt.date

    due_before_release = frame["release_date"].notna() & (
        frame["due_date"] < frame["release_date"]
    )
    if due_before_release.any():
        issues.append(
            ValidationIssue(
                code="DUE_BEFORE_RELEASE",
                column="due_date",
                message=f"Due date is before release date in rows {_row_numbers(due_before_release)}.",
            )
        )

    raw_status = frame["status"].astype("string").str.strip().str.casefold()
    frame["status"] = raw_status.map(STATUS_ALIASES)
    invalid_status = frame["status"].isna()
    if invalid_status.any():
        unknown = sorted(raw_status[invalid_status].dropna().unique())
        issues.append(
            ValidationIssue(
                code="UNKNOWN_STATUS",
                column="status",
                message=(
                    "Unsupported status values: "
                    + ", ".join(unknown)
                    + ". Use active, queued, released, pending, completed, or cancelled."
                ),
            )
        )

    missing_active_duration = frame["status"].isin(ACTIVE_STATUSES) & frame[
        "processing_time"
    ].isna()
    if missing_active_duration.any():
        issues.append(
            ValidationIssue(
                code="MISSING_ACTIVE_PROCESSING_TIME",
                column="processing_time",
                message=(
                    "Remaining processing time is required for current jobs in rows "
                    f"{_row_numbers(missing_active_duration)}. Phase 1 does not estimate it."
                ),
            )
        )

    for column in ("setup_family",):
        frame[column] = frame[column].astype("string").str.strip()
        frame.loc[frame[column].eq(""), column] = pd.NA

    return issues


def _row_numbers(mask: pd.Series) -> str:
    return ", ".join(str(index + 2) for index in mask[mask].index[:10])


def _suggest_source_column(canonical: str, columns: list[str]) -> str | None:
    choices = {normalize_label(column): column for column in columns}
    aliases = [alias for alias, target in ALIAS_TO_CANONICAL.items() if target == canonical]
    matches: list[str] = []
    for alias in aliases:
        matches.extend(get_close_matches(alias, choices, n=1, cutoff=0.55))
    return choices[matches[0]] if matches else None
