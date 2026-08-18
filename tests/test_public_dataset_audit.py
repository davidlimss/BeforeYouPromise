from pathlib import Path

from scripts.audit_production_timing import ACTUAL_FILE, RAW_FILE, audit

ARCHIVE = Path(
    "data/external/production_timing_kaggle/v14/original/production-timing-v14.zip"
)


def test_candidate_a_source_integrity_and_shapes() -> None:
    report = audit(ARCHIVE)

    assert report["archive"]["sha256"] == (
        "faca129aee76f76afef509d1fe48282f403f6c471f127ca1c472543adf30fa22"
    )
    assert report["archive"]["zip_integrity"] == "PASS"
    assert report["tables"][ACTUAL_FILE]["row_count"] == 11_033
    assert report["tables"][ACTUAL_FILE]["column_count"] == 10
    assert report["tables"][RAW_FILE]["row_count"] == 33_989
    assert report["tables"][RAW_FILE]["column_count"] == 8


def test_candidate_a_remains_outside_model_roles() -> None:
    report = audit(ARCHIVE)

    assert report["qualification"]["dataset_type"] == "UNKNOWN"
    assert report["qualification"]["ml_training_contract"] == "NOT_QUALIFIED"
    assert report["qualification"]["model_usage"] == "NONE"
    assert report["tables"][RAW_FILE]["time"]["nonpositive_rows"] == 16_888
    assert report["tables"][RAW_FILE]["exact_duplicate_rows"] == 2_330
    assert report["cross_file"]["exact_business_key_matches"] == 0
    assert report["cross_file"]["safe_join_or_aggregation_available"] is False
