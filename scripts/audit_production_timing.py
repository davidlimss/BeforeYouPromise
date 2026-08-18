"""Profile the Kaggle Production Timing source without cleaning or model training."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pandas as pd

ACTUAL_FILE = "data actual time work 2023.csv"
RAW_FILE = "production_timing.csv"
EXPECTED_MEMBERS = {ACTUAL_FILE, RAW_FILE}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def quantiles(series: pd.Series) -> dict[str, float]:
    values = pd.to_numeric(series, errors="coerce")
    return {
        str(level): float(values.quantile(level))
        for level in (0, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1)
    }


def profile_table(name: str, raw: bytes) -> tuple[pd.DataFrame, dict[str, Any]]:
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    posting_date = pd.to_datetime(frame["Posting Date"], errors="coerce")
    duration = pd.to_numeric(frame["Time"], errors="coerce")
    quantity = pd.to_numeric(frame["Quantity"], errors="coerce")
    orders = frame.groupby("Order No.", dropna=False)

    report: dict[str, Any] = {
        "filename": name,
        "sha256": sha256_bytes(raw),
        "bytes": len(raw),
        "row_count": len(frame),
        "column_count": len(frame.columns),
        "columns": list(frame.columns),
        "dtypes": {column: str(dtype) for column, dtype in frame.dtypes.items()},
        "missing_by_column": {
            column: int(count) for column, count in frame.isna().sum().items()
        },
        "exact_duplicate_rows": int(frame.duplicated().sum()),
        "unique_values_by_column": {
            column: int(frame[column].nunique(dropna=True)) for column in frame.columns
        },
        "posting_date": {
            "invalid_rows": int(posting_date.isna().sum()),
            "minimum": posting_date.min().date().isoformat(),
            "maximum": posting_date.max().date().isoformat(),
            "unique_dates": int(posting_date.nunique()),
        },
        "time": {
            "missing_rows": int(duration.isna().sum()),
            "zero_rows": int(duration.eq(0).sum()),
            "negative_rows": int(duration.lt(0).sum()),
            "nonpositive_rows": int(duration.le(0).sum()),
            "quantiles": quantiles(duration),
        },
        "quantity": {
            "missing_rows": int(quantity.isna().sum()),
            "zero_rows": int(quantity.eq(0).sum()),
            "negative_rows": int(quantity.lt(0).sum()),
            "nonpositive_rows": int(quantity.le(0).sum()),
            "quantiles": quantiles(quantity),
        },
        "order_structure": {
            "unique_orders": int(frame["Order No."].nunique()),
            "orders_with_multiple_items": int((orders["Item"].nunique() > 1).sum()),
            "orders_with_multiple_quantities": int(
                (orders["Quantity"].nunique() > 1).sum()
            ),
            "orders_with_multiple_departments": int(
                (orders["Department"].nunique() > 1).sum()
            ),
            "orders_with_multiple_posting_dates": int(
                (orders["Posting Date"].nunique() > 1).sum()
            ),
            "orders_with_multiple_sales_orders": int(
                (orders["Sales order"].nunique() > 1).sum()
            ),
            "rows_in_repeated_order_department_groups": int(
                frame.duplicated(["Order No.", "Department"], keep=False).sum()
            ),
            "repeated_order_department_groups": int(
                (
                    frame.groupby(["Order No.", "Department"], dropna=False).size() > 1
                ).sum()
            ),
        },
        "valid_positive_time_and_quantity_rows": int(
            (duration.gt(0) & quantity.gt(0)).sum()
        ),
    }
    return frame, report


def cross_file_report(actual: pd.DataFrame, raw: pd.DataFrame) -> dict[str, Any]:
    business_key = [
        "Posting Date",
        "Order No.",
        "Item",
        "Quantity",
        "Department",
        "Time",
        "Sales order",
    ]
    actual_keys = actual[business_key].drop_duplicates()
    raw_keys = raw[business_key].drop_duplicates()
    exact_matches = actual_keys.merge(raw_keys, on=business_key, how="inner")

    normalized_raw = raw.copy()
    normalized_raw["_normalized_department"] = normalized_raw["Department"].replace(
        {
            "Machine Carpentry": "machine",
            "Control & Packing": "Control&Packing",
        }
    )
    raw_order_departments = normalized_raw[
        ["Order No.", "_normalized_department"]
    ].drop_duplicates()
    order_department_matches = actual[["Order No.", "Department"]].merge(
        raw_order_departments,
        left_on=["Order No.", "Department"],
        right_on=["Order No.", "_normalized_department"],
        how="inner",
    )

    return {
        "shared_unique_orders": len(set(actual["Order No."]) & set(raw["Order No."])),
        "actual_unique_business_key_rows": len(actual_keys),
        "raw_unique_business_key_rows": len(raw_keys),
        "exact_business_key_matches": len(exact_matches),
        "actual_rows_with_normalized_order_department_match": len(
            order_department_matches
        ),
        "relationship_is_documented": False,
        "safe_join_or_aggregation_available": False,
    }


def source_specific_report(actual: pd.DataFrame, raw: pd.DataFrame) -> dict[str, Any]:
    positive_actual = actual[(actual["Time"] > 0) & (actual["Quantity"] > 0)].copy()
    item_department_counts = positive_actual.groupby(["Item", "Department"]).size()
    positive_raw = raw[(raw["Time"] > 0) & (raw["Quantity"] > 0)]

    direct_correlation = positive_actual[["Time", "Direct \nCost"]].corr().iloc[0, 1]
    overhead_correlation = (
        positive_actual[["Time", "Overhead \nCost"]].corr().iloc[0, 1]
    )

    return {
        "actual_file": {
            "valid_unique_orders": int(positive_actual["Order No."].nunique()),
            "department_counts": {
                name: int(count)
                for name, count in positive_actual["Department"].value_counts().items()
            },
            "item_department_groups": len(item_department_counts),
            "item_department_groups_with_at_least_100_rows": int(
                item_department_counts.ge(100).sum()
            ),
            "direct_cost_time_correlation": float(direct_correlation),
            "overhead_cost_time_correlation": float(overhead_correlation),
            "has_workcenter_number": False,
            "has_quantity_unit": False,
            "has_time_unit": False,
            "has_completion_status": False,
            "has_start_end_timestamps": False,
            "has_operation_id_or_sequence": False,
        },
        "raw_file": {
            "valid_positive_time_and_quantity_orders": int(
                positive_raw["Order No."].nunique()
            ),
            "orders_with_control_and_packing": int(
                raw.loc[
                    raw["Department"].eq("Control & Packing"), "Order No."
                ].nunique()
            ),
            "orders_with_all_nonpositive_time": int(
                raw.groupby("Order No.")["Time"].max().le(0).sum()
            ),
            "orders_containing_exact_duplicate_rows": int(
                raw.loc[raw.duplicated(keep=False), "Order No."].nunique()
            ),
            "has_quantity_unit": False,
            "has_time_unit": False,
            "has_completion_status": False,
            "has_start_end_timestamps": False,
            "has_operation_id_or_sequence": False,
        },
    }


def audit(archive: Path) -> dict[str, Any]:
    archive_bytes = archive.read_bytes()
    with ZipFile(io.BytesIO(archive_bytes)) as source:
        member_names = set(source.namelist())
        if member_names != EXPECTED_MEMBERS:
            raise ValueError(
                f"Unexpected archive members: expected {sorted(EXPECTED_MEMBERS)}, "
                f"received {sorted(member_names)}"
            )
        frames: dict[str, pd.DataFrame] = {}
        profiles: dict[str, Any] = {}
        for name in sorted(member_names):
            frames[name], profiles[name] = profile_table(name, source.read(name))

    return {
        "audit_schema_version": "production-timing-qualification-v1",
        "archive": {
            "path": archive.as_posix(),
            "bytes": len(archive_bytes),
            "sha256": sha256_bytes(archive_bytes),
            "zip_integrity": "PASS",
        },
        "tables": profiles,
        "cross_file": cross_file_report(frames[ACTUAL_FILE], frames[RAW_FILE]),
        "source_specific": source_specific_report(
            frames[ACTUAL_FILE], frames[RAW_FILE]
        ),
        "qualification": {
            "dataset_type": "UNKNOWN",
            "ml_training_contract": "NOT_QUALIFIED",
            "model_usage": "NONE",
            "hard_blockers": [
                "Time is described as required time, but no evidence establishes whether it is an unknown realized duration or a pre-existing standard/planned value.",
                "The Time unit and Quantity unit are not documented.",
                "Posting Date is a transfer-posting date, not an order-received, start, end, or completion timestamp.",
                "No completion status, operation identifier/sequence, or active-time measurement boundary is available.",
                "The two files have no documented join or aggregation rule and contradict the stated one-item-per-order grain.",
                "The originating factory and data-collection process are not identified independently of the uploader claim.",
            ],
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = audit(args.archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote qualification profile to {args.output}")
    print("ML training contract: NOT_QUALIFIED")


if __name__ == "__main__":
    main()
