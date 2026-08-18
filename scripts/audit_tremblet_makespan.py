"""Audit the Tremblet et al. makespan dataset without fitting any model."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pandas as pd

ARCHIVE_SHA256 = "8f4ba86ec5c50c69c4897e247452d40fc106c726733be458bd50306e0a2244e0"
ARCHIVE_MD5 = "25c15b893c5972cc386e6adb34e67ff6"
METADATA_SHA256 = "6766ce7e52215e455df23efe84d46d0d4bd1495111c0755c646c3e4b5a8cdb4a"
TARGET_COLUMN = "Objective value"
NATIVE_TIME_UNIT = "native_fjsp_time_unit"
QUALIFICATION = "QUALIFIED_WITH_SCOPE_LIMITATION"
DATASET_CLASSIFICATION = "PEER_REVIEWED_PUBLIC_BENCHMARK"

MAIN_INSTANCES = ("mt6", "mt10", "mt20")
SUPPORTS = ((1, 5), (5, 20), (10, 40))
SETUPLESS_INSTANCES = tuple(f"mk{index}" for index in range(1, 11)) + MAIN_INSTANCES
EXPECTED_MEMBERS = {
    *(
        f"IJPR_({low}_{high})_{instance}.csv"
        for low, high in SUPPORTS
        for instance in MAIN_INSTANCES
    ),
    *(f"IJPR_setupless_(1_5)_{instance}.csv" for instance in SETUPLESS_INSTANCES),
}

MEMBER_PATTERN = re.compile(
    r"^IJPR_(?P<setupless>setupless_)?"
    r"\((?P<support_low>\d+)_(?P<support_high>\d+)\)_"
    r"(?P<instance>(?:mt|mk)\d+)\.csv$"
)
FEATURE_PATTERN = re.compile(r"^Lot size for product (?P<index>\d+)$")


def file_hash(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def quantiles(series: pd.Series) -> dict[str, float]:
    numeric = pd.to_numeric(series, errors="coerce")
    return {
        str(level): float(numeric.quantile(level))
        for level in (0, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1)
    }


def parsed_member_name(name: str) -> dict[str, Any]:
    match = MEMBER_PATTERN.fullmatch(name)
    if match is None:
        raise ValueError(f"Unexpected archive member name: {name}")
    low = int(match.group("support_low"))
    high = int(match.group("support_high"))
    setupless = match.group("setupless") is not None
    instance = match.group("instance")
    is_paper_aligned = not setupless and instance in MAIN_INSTANCES
    return {
        "benchmark_instance": instance,
        "benchmark_family": "Hurink" if instance.startswith("mt") else "Brandimarte",
        "lot_size_support": [low, high],
        "setup_regime": "without_sequence_dependent_setup"
        if setupless
        else "with_sequence_dependent_setup",
        "archive_role": (
            "paper_aligned_primary_benchmark"
            if is_paper_aligned
            else "supplementary_robustness_benchmark"
        ),
    }


def profile_member(name: str, raw: bytes) -> dict[str, Any]:
    semantics = parsed_member_name(name)
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    feature_columns = [column for column in frame.columns if column != TARGET_COLUMN]
    expected_features = [
        f"Lot size for product {index}" for index in range(len(feature_columns))
    ]
    if list(frame.columns) != [*expected_features, TARGET_COLUMN]:
        raise ValueError(f"Unexpected schema in {name}: {list(frame.columns)}")

    low, high = semantics["lot_size_support"]
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    target = numeric[TARGET_COLUMN]
    features = numeric[feature_columns]
    feature_ranges = {
        column: {
            "minimum": float(features[column].min()),
            "maximum": float(features[column].max()),
            "mean": float(features[column].mean()),
            "standard_deviation": float(features[column].std()),
            "quantiles": quantiles(features[column]),
            "target_pearson_correlation": float(features[column].corr(target)),
        }
        for column in feature_columns
    }
    nonfinite_cells = int((~features.map(math.isfinite)).sum().sum()) + int(
        (~target.map(math.isfinite)).sum()
    )

    return {
        "filename": name,
        "bytes": len(raw),
        "sha256": sha256_bytes(raw),
        **semantics,
        "row_count": len(frame),
        "documented_row_count": 10_000,
        "row_count_difference_from_documentation": int(len(frame) - 10_000),
        "column_count": len(frame.columns),
        "feature_count": len(feature_columns),
        "feature_columns": feature_columns,
        "target_column": TARGET_COLUMN,
        "dtypes": {column: str(dtype) for column, dtype in frame.dtypes.items()},
        "missing_cells": int(frame.isna().sum().sum()),
        "missing_by_column": {
            column: int(count) for column, count in frame.isna().sum().items()
        },
        "nonfinite_numeric_cells": nonfinite_cells,
        "exact_duplicate_rows": int(frame.duplicated().sum()),
        "duplicate_feature_vectors": int(frame.duplicated(feature_columns).sum()),
        "constant_columns": [
            column
            for column in frame.columns
            if frame[column].nunique(dropna=False) <= 1
        ],
        "lot_size_support_violations": int(
            ((features < low) | (features > high)).sum().sum()
        ),
        "feature_ranges": feature_ranges,
        "target": {
            "semantic_name": "solver_found_plan_makespan",
            "unit": NATIVE_TIME_UNIT,
            "minimum": float(target.min()),
            "maximum": float(target.max()),
            "mean": float(target.mean()),
            "standard_deviation": float(target.std()),
            "quantiles": quantiles(target),
            "unique_values": int(target.nunique()),
            "nonpositive_rows": int(target.le(0).sum()),
            "integer_valued_rows": int(target.mod(1).eq(0).sum()),
            "solver_status_per_row_available": False,
            "best_bound_per_row_available": False,
            "optimality_gap_per_row_available": False,
        },
    }


def validate_metadata(metadata: dict[str, Any]) -> None:
    if metadata.get("id") != 8_081_180:
        raise ValueError("Zenodo metadata does not describe record 8081180")
    files = metadata.get("files", [])
    if len(files) != 1 or files[0].get("key") != "IJPR_lot-sizes_instance.zip":
        raise ValueError("Zenodo file manifest differs from the qualified source")
    checksum = files[0].get("checksum", "")
    if checksum != f"md5:{ARCHIVE_MD5}":
        raise ValueError(f"Zenodo checksum changed: {checksum}")


def audit(archive: Path, metadata_path: Path) -> dict[str, Any]:
    archive_sha256 = file_hash(archive, "sha256")
    archive_md5 = file_hash(archive, "md5")
    metadata_sha256 = file_hash(metadata_path, "sha256")
    if archive_sha256 != ARCHIVE_SHA256 or archive_md5 != ARCHIVE_MD5:
        raise ValueError(
            "Archive checksum does not match the qualified Zenodo download"
        )
    if metadata_sha256 != METADATA_SHA256:
        raise ValueError("Captured Zenodo metadata checksum does not match")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
    validate_metadata(metadata)
    with ZipFile(archive) as source:
        corrupt_member = source.testzip()
        if corrupt_member is not None:
            raise ValueError(f"ZIP CRC check failed for {corrupt_member}")
        member_names = set(source.namelist())
        if member_names != EXPECTED_MEMBERS:
            raise ValueError(
                f"Unexpected archive members: expected {sorted(EXPECTED_MEMBERS)}, "
                f"received {sorted(member_names)}"
            )
        tables = {
            name: profile_member(name, source.read(name))
            for name in sorted(member_names)
        }

    paper_aligned = [
        name
        for name, table in tables.items()
        if table["archive_role"] == "paper_aligned_primary_benchmark"
    ]
    supplementary = sorted(set(tables) - set(paper_aligned))
    all_tables = list(tables.values())
    row_count_mismatches = [
        table["filename"] for table in all_tables if table["row_count"] != 10_000
    ]
    dimensions: dict[str, int] = {}
    for table in all_tables:
        key = str(table["feature_count"])
        dimensions[key] = dimensions.get(key, 0) + 1

    return {
        "audit_schema_version": "tremblet-makespan-qualification-v1",
        "generated_by": "scripts/audit_tremblet_makespan.py",
        "training_performed": False,
        "source": {
            "zenodo_record": 8_081_180,
            "doi": "10.5281/zenodo.8081180",
            "concept_doi": "10.5281/zenodo.8081179",
            "title": metadata["metadata"]["title"],
            "publication_date": metadata["metadata"]["publication_date"],
            "license": metadata["metadata"]["license"]["id"],
            "access_right": metadata["metadata"]["access_right"],
            "archive": {
                "path": archive.as_posix(),
                "bytes": archive.stat().st_size,
                "sha256": archive_sha256,
                "md5": archive_md5,
                "zenodo_md5_match": True,
                "zip_integrity": "PASS",
                "member_count": len(tables),
            },
            "captured_metadata": {
                "path": metadata_path.as_posix(),
                "bytes": metadata_path.stat().st_size,
                "sha256": metadata_sha256,
            },
        },
        "corpus_summary": {
            "csv_count": len(tables),
            "base_benchmark_instance_count": 13,
            "environment_configuration_count": len(tables),
            "total_rows": sum(table["row_count"] for table in all_tables),
            "paper_aligned_primary_csv_count": len(paper_aligned),
            "supplementary_robustness_csv_count": len(supplementary),
            "paper_aligned_primary_files": sorted(paper_aligned),
            "supplementary_robustness_files": supplementary,
            "feature_dimension_csv_counts": dimensions,
            "files_with_documented_row_count_mismatch": row_count_mismatches,
            "missing_cells": sum(table["missing_cells"] for table in all_tables),
            "nonfinite_numeric_cells": sum(
                table["nonfinite_numeric_cells"] for table in all_tables
            ),
            "exact_duplicate_rows": sum(
                table["exact_duplicate_rows"] for table in all_tables
            ),
            "duplicate_feature_vectors": sum(
                table["duplicate_feature_vectors"] for table in all_tables
            ),
            "constant_columns": sorted(
                {column for table in all_tables for column in table["constant_columns"]}
            ),
            "lot_size_support_violations": sum(
                table["lot_size_support_violations"] for table in all_tables
            ),
        },
        "tables": tables,
        "semantics": {
            "row_grain": "one sampled lot-size vector for one fixed FJSP benchmark environment",
            "feature_semantics": "pre-solve lot quantities, indexed within an environment",
            "target_semantics": "makespan returned by CP Optimizer for the complete plan",
            "target_unit": NATIVE_TIME_UNIT,
            "target_generation_method": "time-limited IBM ILOG CP Optimizer scheduling solve",
            "target_availability_at_decision_time": "not available until the detailed scheduling solve is performed",
            "target_role_in_beforeyoupromise": "offline surrogate benchmark for fast plan-level capacity estimation",
            "target_is_individual_job_duration": False,
            "target_is_plan_level_capacity_consumption": True,
            "fixed_within_csv": [
                "routing and operation sequence",
                "eligible resources and flexibility",
                "unit processing-time parameters",
                "setup regime",
            ],
            "varies_by_row": [
                "lot-size vector",
                "scaled processing requirements",
                "solver-found makespan",
            ],
            "optimality_proven_per_row": False,
        },
        "generation_evidence": {
            "paper_main_experiment_time_limit": "1 hour per scheduling problem",
            "zenodo_description_time_limit": "5 hours per sample",
            "time_limit_discrepancy_resolved": False,
            "zenodo_claimed_rows_per_csv": 10_000,
            "files_with_10_001_rows": len(row_count_mismatches),
            "solver": "IBM ILOG CP Optimizer",
            "main_paper_environments": ["mt6", "mt10", "mt20"],
            "all_archive_base_benchmark_instances": [
                "mt6",
                "mt10",
                "mt20",
                "mk1",
                "mk2",
                "mk3",
                "mk4",
                "mk5",
                "mk6",
                "mk7",
                "mk8",
                "mk9",
                "mk10",
            ],
            "lot_size_sampling_distribution": "continuous uniform",
            "lot_size_sampling_supports": [[1, 5], [5, 20], [10, 40]],
            "zenodo_claimed_samples_per_csv": 10_000,
            "archive_includes_additional_setupless_environments": True,
            "paper_reported_average_gap_percent": {
                "mt6_all_supports": 0.0,
                "mt10_1_5": 9.6,
                "mt10_5_20": 0.0,
                "mt10_10_40": 0.0,
                "mt20_1_5": 29.3,
                "mt20_5_20": 21.1,
                "mt20_10_40": 14.9,
            },
            "archive_has_row_level_solver_status_or_gap": False,
            "reproducible_label_generation_from_archive_alone": False,
            "missing_reproduction_inputs": [
                "underlying routing and operation data",
                "unit processing-time matrices",
                "setup matrices",
                "random seeds",
                "complete solver version and parameters",
                "row-level solver logs, bounds, statuses, and gaps",
            ],
            "safe_target_name": "solver_found_plan_makespan",
        },
        "leakage_classification": {
            "lot_size_columns": "INPUT_PLAN_INFORMATION",
            "objective_value": "SOLVER_GENERATED_TARGET",
            "filename_instance_support_setup": "INSTANCE_IDENTIFIER_GROUPING_ONLY",
            "post_solution_predictor_columns_present": False,
            "solver_status_bound_or_gap_columns_present": False,
            "product_indices_align_across_instances": False,
        },
        "evaluation_contract": {
            "regime_a": {
                "name": "in_instance_generalization",
                "defensible": True,
                "split_unit": "rows within one CSV",
                "claim": "new lot-size combinations for the same fixed environment and sampled support",
            },
            "regime_b": {
                "name": "cross_instance_generalization",
                "defensible_from_archive_alone": False,
                "required_split_unit": "entire benchmark instance or environment",
                "blockers": [
                    "feature dimensions vary across CSVs",
                    "product indices have only environment-local meaning",
                    "CSV rows omit routing, resource, processing-time, flexibility, and setup descriptors",
                ],
            },
            "naive_pooled_random_row_split_is_valid_for_cross_instance_claims": False,
            "uncertainty_calibration": {
                "suitable": True,
                "scope": "held-out in-instance solver-found labels only",
                "limitations": [
                    "coverage would describe solver-found labels, not unknown true optima",
                    "coverage would not transfer to real-factory outcomes",
                    "calibration must remain separated by environment or use an explicitly justified grouped design",
                ],
            },
            "final_benchmark_evaluation": {
                "suitable": True,
                "scope": "untouched in-instance holdout for each of the nine paper-aligned CSVs",
                "not_suitable_for": [
                    "cross-instance claims from a pooled row split",
                    "real-industrial or operational promise validation",
                ],
            },
        },
        "runtime_compatibility": {
            "classification": "C_ARCHITECTURE_CHANGE_REQUIRED",
            "current_runtime_target": "individual-job processing duration consumed by CP-SAT",
            "candidate_target": "whole-plan makespan produced by a detailed scheduling solve",
            "direct_adapter_is_semantically_valid": False,
            "allowed_current_use": "offline benchmark only",
        },
        "qualification": {
            "dataset_classification": DATASET_CLASSIFICATION,
            "ml_data_contract": QUALIFICATION,
            "primary_benchmark_answer": "YES_WITH_SCOPE_LIMITATIONS",
            "authorized_scope": "offline in-instance plan-makespan benchmarking",
            "competition_evidence_role": "PRIMARY_ML_BENCHMARK_WITH_SCOPE_LIMITATIONS",
            "primary_files": sorted(paper_aligned),
            "supplementary_files": supplementary,
            "operational_promise_authorization": "DENY",
            "model_training_authorization_for_this_phase": "DENY",
            "scope_limitations": [
                "synthetic benchmark instances are not observed factory history",
                "target units are native benchmark units rather than documented minutes or hours",
                "row-level solver optimality, bound, gap, and status are unavailable",
                "paper and Zenodo descriptions disagree on the solver time budget",
                "19 CSVs contain 10,001 rows despite the documented 10,000",
                "cross-instance generalization is not supported by the CSV schema alone",
                "target is whole-plan makespan, not per-job processing duration",
            ],
        },
    }


def acquisition_timestamp(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()


def provenance(
    profile: dict[str, Any], archive: Path, metadata: Path
) -> dict[str, Any]:
    return {
        "provenance_schema_version": "external-dataset-provenance-v1",
        "dataset_id": "tremblet_makespan_zenodo_8081180",
        "dataset_classification": DATASET_CLASSIFICATION,
        "qualification": QUALIFICATION,
        "source_record": {
            "title": "Instances for makespan estimation",
            "doi": "10.5281/zenodo.8081180",
            "url": "https://zenodo.org/records/8081180",
            "creator": "Tremblet David",
            "publication_date": "2023-06-26",
            "license": "CC-BY-4.0",
        },
        "linked_paper": {
            "title": "Makespan estimation in a flexible job-shop scheduling environment using machine learning",
            "authors": ["David Tremblet", "Simon Thevenin", "Alexandre Dolgui"],
            "journal": "International Journal of Production Research",
            "year": 2024,
            "volume": 62,
            "issue": 10,
            "pages": "3654-3670",
            "doi": "10.1080/00207543.2023.2245918",
            "publisher_url": "https://www.tandfonline.com/doi/full/10.1080/00207543.2023.2245918",
            "relationship_evidence": "The publisher data-availability statement links Zenodo DOI 10.5281/zenodo.8081180.",
        },
        "downloaded_files": [
            {
                "path": archive.as_posix(),
                "source_url": "https://zenodo.org/api/records/8081180/files/IJPR_lot-sizes_instance.zip/content",
                "downloaded_at_utc": acquisition_timestamp(archive),
                "bytes": archive.stat().st_size,
                "sha256": profile["source"]["archive"]["sha256"],
                "md5": profile["source"]["archive"]["md5"],
                "zenodo_md5_match": True,
            },
            {
                "path": metadata.as_posix(),
                "source_url": "https://zenodo.org/api/records/8081180",
                "downloaded_at_utc": acquisition_timestamp(metadata),
                "bytes": metadata.stat().st_size,
                "sha256": profile["source"]["captured_metadata"]["sha256"],
            },
        ],
        "archive_members": [
            {
                "filename": table["filename"],
                "bytes": table["bytes"],
                "sha256": table["sha256"],
                "rows": table["row_count"],
                "features": table["feature_count"],
                "benchmark_instance": table["benchmark_instance"],
                "lot_size_support": table["lot_size_support"],
                "setup_regime": table["setup_regime"],
                "archive_role": table["archive_role"],
            }
            for table in profile["tables"].values()
        ],
        "qualification_profile": "data/external/tremblet_makespan/qualification_profile.json",
        "raw_files_modified": False,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provenance-output", type=Path)
    return parser.parse_args()


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    args = parse_args()
    result = audit(args.archive, args.metadata)
    write_json(args.output, result)
    if args.provenance_output is not None:
        write_json(
            args.provenance_output,
            provenance(result, args.archive, args.metadata),
        )
    print(f"Wrote qualification profile to {args.output}")
    print(f"ML data contract: {QUALIFICATION}")
    print("Training performed: NO")


if __name__ == "__main__":
    main()
