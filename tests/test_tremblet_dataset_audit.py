import json
from pathlib import Path
from typing import Any

import pytest

from scripts.audit_tremblet_makespan import audit

BASE = Path("data/raw/external/tremblet_makespan/zenodo_8081180")
ARCHIVE = BASE / "IJPR_lot-sizes_instance.zip"
METADATA = BASE / "zenodo_record_8081180.json"
PROVENANCE = Path("data/provenance/tremblet_makespan.json")


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return audit(ARCHIVE, METADATA)


def test_downloaded_source_and_manifest_are_immutable_and_complete(
    report: dict[str, Any],
) -> None:
    assert report["source"]["archive"] == {
        "path": ARCHIVE.as_posix(),
        "bytes": 26_141_932,
        "sha256": "8f4ba86ec5c50c69c4897e247452d40fc106c726733be458bd50306e0a2244e0",
        "md5": "25c15b893c5972cc386e6adb34e67ff6",
        "zenodo_md5_match": True,
        "zip_integrity": "PASS",
        "member_count": 22,
    }
    assert report["source"]["captured_metadata"]["sha256"] == (
        "6766ce7e52215e455df23efe84d46d0d4bd1495111c0755c646c3e4b5a8cdb4a"
    )


def test_all_csvs_are_profiled_without_silent_row_removal(
    report: dict[str, Any],
) -> None:
    summary = report["corpus_summary"]
    assert summary["csv_count"] == 22
    assert summary["total_rows"] == 220_019
    assert summary["paper_aligned_primary_csv_count"] == 9
    assert summary["supplementary_robustness_csv_count"] == 13
    assert len(summary["files_with_documented_row_count_mismatch"]) == 19
    assert summary["missing_cells"] == 0
    assert summary["nonfinite_numeric_cells"] == 0
    assert summary["exact_duplicate_rows"] == 0
    assert summary["duplicate_feature_vectors"] == 0
    assert summary["constant_columns"] == []
    assert summary["lot_size_support_violations"] == 0


def test_target_is_plan_makespan_in_native_units_not_job_duration(
    report: dict[str, Any],
) -> None:
    semantics = report["semantics"]
    assert semantics["target_unit"] == "native_fjsp_time_unit"
    assert semantics["target_is_plan_level_capacity_consumption"] is True
    assert semantics["target_is_individual_job_duration"] is False
    assert semantics["optimality_proven_per_row"] is False
    assert all(
        table["target"]["integer_valued_rows"] == table["row_count"]
        for table in report["tables"].values()
    )


def test_qualification_is_scoped_and_does_not_authorize_runtime_use(
    report: dict[str, Any],
) -> None:
    qualification = report["qualification"]
    assert qualification["dataset_classification"] == ("PEER_REVIEWED_PUBLIC_BENCHMARK")
    assert qualification["ml_data_contract"] == "QUALIFIED_WITH_SCOPE_LIMITATION"
    assert qualification["primary_benchmark_answer"] == "YES_WITH_SCOPE_LIMITATIONS"
    assert qualification["operational_promise_authorization"] == "DENY"
    assert qualification["model_training_authorization_for_this_phase"] == "DENY"
    assert report["runtime_compatibility"]["classification"] == (
        "C_ARCHITECTURE_CHANGE_REQUIRED"
    )
    assert report["training_performed"] is False


def test_provenance_lists_every_embedded_file_with_sha256() -> None:
    provenance = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    members = provenance["archive_members"]
    assert len(members) == 22
    assert len({member["filename"] for member in members}) == 22
    assert all(len(member["sha256"]) == 64 for member in members)
    assert provenance["raw_files_modified"] is False
