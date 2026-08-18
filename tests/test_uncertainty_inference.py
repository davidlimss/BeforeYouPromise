from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from ai.inference.processing_time import ProcessingTimePredictor
from ai.training.model_comparison import run_model_comparison
from ai.training.uncertainty import calibrate_uncertainty

HISTORY = Path("data/demo/historical_processing_times.csv")


@pytest.fixture(scope="module")
def uncertainty_artifacts(tmp_path_factory: pytest.TempPathFactory) -> Path:
    artifact_directory = tmp_path_factory.mktemp("phase3") / "artifacts"
    run_model_comparison(HISTORY, artifact_directory)
    calibrate_uncertainty(HISTORY, artifact_directory)
    return artifact_directory


def test_calibration_persists_auditable_residual_interval(
    uncertainty_artifacts: Path,
) -> None:
    payload = json.loads(
        (uncertainty_artifacts / "uncertainty_calibration.json").read_text(
            encoding="utf-8"
        )
    )

    assert payload["method"] == "leave_one_out_absolute_residual_interval"
    assert payload["nominal_coverage"] == pytest.approx(0.8)
    assert payload["calibration_rows"] == 8
    assert len(payload["residual_records"]) == 8
    assert payload["global_interval_radius"] > 0
    assert "Formal marginal coverage is not claimed" in payload["coverage_statement"]


def test_normal_prediction_exposes_interval_and_medium_confidence(
    uncertainty_artifacts: Path,
) -> None:
    result = ProcessingTimePredictor(uncertainty_artifacts).predict(
        quantity=480,
        product_family="A",
        workcenter="M1",
    )

    assert result.lower_bound < result.predicted_processing_time < result.upper_bound
    assert result.nominal_coverage == pytest.approx(0.8)
    assert result.confidence_label == "MEDIUM"
    assert result.guardrails.comparable_historical_rows == 4
    assert result.guardrails.triggered_reasons == []
    assert result.low_confidence_fallback.required is False
    assert result.warnings


def test_unseen_category_forces_low_confidence_fallback(
    uncertainty_artifacts: Path,
) -> None:
    result = ProcessingTimePredictor(uncertainty_artifacts).predict(
        quantity=480,
        product_family="UNSEEN",
        workcenter="M1",
    )

    assert result.confidence_label == "LOW"
    assert result.guardrails.unseen_categories == ["product_family"]
    assert "unseen_categories" in result.guardrails.triggered_reasons
    assert result.low_confidence_fallback.required is True
    assert result.low_confidence_fallback.processing_time == result.upper_bound


def test_strong_numeric_ood_forces_low_confidence_fallback(
    uncertainty_artifacts: Path,
) -> None:
    result = ProcessingTimePredictor(uncertainty_artifacts).predict(
        quantity=2000,
        product_family="A",
        workcenter="M1",
    )

    assert result.confidence_label == "LOW"
    assert result.guardrails.strongly_out_of_distribution == ["quantity"]
    assert "strongly_out_of_distribution" in result.guardrails.triggered_reasons
    assert result.lower_bound <= result.predicted_processing_time <= result.upper_bound


def test_larger_quantity_is_re_evaluated_and_does_not_reuse_smaller_prediction(
    uncertainty_artifacts: Path,
) -> None:
    predictor = ProcessingTimePredictor(uncertainty_artifacts)

    smaller = predictor.predict(
        quantity=400,
        product_family="A",
        workcenter="M1",
    )
    larger = predictor.predict(
        quantity=600,
        product_family="A",
        workcenter="M1",
    )

    assert larger.predicted_processing_time > smaller.predicted_processing_time
    assert larger.upper_bound > smaller.upper_bound


def test_mild_extrapolation_remains_visible_without_strong_ood(
    uncertainty_artifacts: Path,
) -> None:
    result = ProcessingTimePredictor(uncertainty_artifacts).predict(
        quantity=600,
        product_family="A",
        workcenter="M1",
    )

    assert result.guardrails.outside_observed_range == ["quantity"]
    assert result.guardrails.strongly_out_of_distribution == []
    assert result.confidence_label == "MEDIUM"
    assert any("outside the observed range" in warning for warning in result.warnings)


def test_unobserved_category_combination_is_insufficient_comparable_history(
    uncertainty_artifacts: Path,
) -> None:
    result = ProcessingTimePredictor(uncertainty_artifacts).predict(
        quantity=400,
        product_family="A",
        workcenter="M2",
    )

    assert result.guardrails.unseen_categories == []
    assert result.guardrails.comparable_historical_rows == 0
    assert result.guardrails.insufficient_comparable_data is True
    assert result.confidence_label == "LOW"
    assert "insufficient_comparable_historical_data" in result.guardrails.triggered_reasons


def test_excessively_wide_interval_forces_low_confidence_fallback(
    uncertainty_artifacts: Path,
    tmp_path: Path,
) -> None:
    copied_artifacts = tmp_path / "artifacts"
    shutil.copytree(uncertainty_artifacts, copied_artifacts)
    calibration_path = copied_artifacts / "uncertainty_calibration.json"
    payload = json.loads(calibration_path.read_text(encoding="utf-8"))
    payload["guardrail_policy"]["maximum_relative_interval_width"] = 0.01
    calibration_path.write_text(json.dumps(payload), encoding="utf-8")

    result = ProcessingTimePredictor(copied_artifacts).predict(
        quantity=480,
        product_family="A",
        workcenter="M1",
    )

    assert result.guardrails.excessively_wide_uncertainty is True
    assert result.confidence_label == "LOW"
    assert "excessively_wide_uncertainty" in result.guardrails.triggered_reasons
    assert result.low_confidence_fallback.action == "MANUAL_REVIEW_USE_UPPER_BOUND"


def test_inference_refuses_missing_uncertainty_artifact(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    run_model_comparison(HISTORY, artifacts)

    with pytest.raises(FileNotFoundError, match="uncertainty_calibration.json"):
        ProcessingTimePredictor(artifacts)
