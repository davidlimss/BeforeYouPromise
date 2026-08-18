"""Offline uncertainty-aware processing-time inference with explicit guardrails."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd


@dataclass(frozen=True)
class LowConfidenceFallback:
    required: bool
    action: str
    processing_time: float | None
    reason: str | None


@dataclass(frozen=True)
class GuardrailAssessment:
    unseen_categories: list[str]
    strongly_out_of_distribution: list[str]
    outside_observed_range: list[str]
    comparable_historical_rows: int
    insufficient_comparable_data: bool
    interval_width: float
    relative_interval_width: float
    excessively_wide_uncertainty: bool
    triggered_reasons: list[str]


@dataclass(frozen=True)
class ProcessingTimePrediction:
    predicted_processing_time: float
    lower_bound: float
    upper_bound: float
    nominal_coverage: float
    confidence_label: str
    low_confidence_fallback: LowConfidenceFallback
    guardrails: GuardrailAssessment
    unit: str
    selected_model: str
    model_version: str
    artifact_commitment_allowed: bool
    authorization_reason: str
    warnings: list[str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProcessingTimePredictor:
    """Offline inference wrapper; intentionally not connected to FastAPI or a UI."""

    def __init__(self, artifact_directory: Path) -> None:
        self.artifact_directory = artifact_directory
        self.model = joblib.load(artifact_directory / "best_model.joblib")
        self.preprocessor = joblib.load(artifact_directory / "preprocessing.joblib")
        self.feature_schema = _read_json(artifact_directory / "feature_schema.json")
        self.metadata = _read_json(artifact_directory / "reproducibility_metadata.json")
        calibration_path = artifact_directory / "uncertainty_calibration.json"
        if not calibration_path.exists():
            raise FileNotFoundError(
                "uncertainty_calibration.json is required; run "
                "`python -m ai.training.uncertainty_run` first."
            )
        self.calibration = _read_json(calibration_path)
        if self.calibration["dataset_sha256"] != self.metadata["dataset_sha256"]:
            raise ValueError("Uncertainty and model artifacts refer to different datasets.")
        if self.calibration["selected_model"] != self.metadata["selected_model"]:
            raise ValueError("Uncertainty and model artifacts refer to different estimators.")
        model_policy = self.metadata.get("decision_policy", {})
        calibration_policy = self.calibration.get("decision_policy", {})
        model_allowed = bool(model_policy.get("automatic_commitment_allowed", False))
        calibration_allowed = bool(
            calibration_policy.get("automatic_commitment_allowed", False)
        )
        self.artifact_commitment_allowed = model_allowed and calibration_allowed
        restrictions = [
            str(policy.get("authorization_reason", "")).strip()
            for policy, allowed in (
                (model_policy, model_allowed),
                (calibration_policy, calibration_allowed),
            )
            if not allowed
        ]
        self.authorization_reason = " ".join(
            reason for reason in dict.fromkeys(restrictions) if reason
        ) or (
            "The model or uncertainty artifact has no explicit automatic-commitment "
            "authorization; runtime therefore fails closed."
        )
        self.model_version = str(
            self.metadata.get(
                "model_version",
                f"{self.metadata['selected_model']}:{self.metadata['dataset_sha256'][:12]}",
            )
        )

    def predict(
        self,
        *,
        quantity: float,
        product_family: str,
        workcenter: str,
    ) -> ProcessingTimePrediction:
        if quantity <= 0:
            raise ValueError("quantity must be greater than zero.")
        if not product_family.strip() or not workcenter.strip():
            raise ValueError("product_family and workcenter must be non-empty.")

        category_values = {
            "product_family": product_family.strip(),
            "workcenter": workcenter.strip(),
        }
        features = pd.DataFrame(
            [{"quantity": float(quantity), **category_values}],
            columns=self.feature_schema["feature_order"],
        )
        transformed = self.preprocessor.transform(features)
        raw_prediction = float(self.model.predict(transformed)[0])

        unseen_categories = self._unseen_categories(category_values)
        group = self._matching_group(category_values)
        comparable_rows = int(group["row_count"]) if group is not None else 0
        policy = self.calibration["guardrail_policy"]
        insufficient_comparable = comparable_rows < int(
            policy["minimum_comparable_rows"]
        )
        numeric_reference = (
            group["numeric_reference"]["quantity"]
            if group is not None
            else self.calibration["numeric_reference"]["quantity"]
        )
        strongly_ood, outside_observed = _quantity_distribution_checks(
            float(quantity), numeric_reference
        )
        interval_radius = float(
            group["interval_radius"]
            if group is not None and not insufficient_comparable
            else self.calibration["global_interval_radius"]
        )
        lower_bound = max(0.0, raw_prediction - interval_radius)
        upper_bound = max(lower_bound, raw_prediction + interval_radius)
        interval_width = upper_bound - lower_bound
        relative_interval_width = interval_width / max(abs(raw_prediction), 1.0)
        excessively_wide = relative_interval_width > float(
            policy["maximum_relative_interval_width"]
        )

        triggered_reasons: list[str] = []
        if unseen_categories:
            triggered_reasons.append("unseen_categories")
        if strongly_ood:
            triggered_reasons.append("strongly_out_of_distribution")
        if insufficient_comparable:
            triggered_reasons.append("insufficient_comparable_historical_data")
        if excessively_wide:
            triggered_reasons.append("excessively_wide_uncertainty")
        if raw_prediction <= 0:
            triggered_reasons.append("non_positive_point_prediction")

        confidence_label = self._confidence_label(
            triggered_reasons=triggered_reasons,
            comparable_rows=comparable_rows,
        )
        rounded_upper = round(upper_bound, 4)
        fallback = LowConfidenceFallback(
            required=confidence_label == "LOW",
            action=(
                "MANUAL_REVIEW_USE_UPPER_BOUND"
                if confidence_label == "LOW"
                else "NONE"
            ),
            processing_time=rounded_upper if confidence_label == "LOW" else None,
            reason=(
                ", ".join(triggered_reasons)
                if confidence_label == "LOW"
                else None
            ),
        )
        warnings = [self.calibration["coverage_statement"]]
        if not self.artifact_commitment_allowed:
            warnings.append(self.authorization_reason)
        if outside_observed:
            warnings.append(
                "Quantity is outside the observed range for its closest comparable group."
            )
        if triggered_reasons:
            warnings.append(
                "Low-confidence guardrail triggered: " + ", ".join(triggered_reasons) + "."
            )

        return ProcessingTimePrediction(
            predicted_processing_time=round(raw_prediction, 4),
            lower_bound=round(lower_bound, 4),
            upper_bound=rounded_upper,
            nominal_coverage=float(self.calibration["nominal_coverage"]),
            confidence_label=confidence_label,
            low_confidence_fallback=fallback,
            guardrails=GuardrailAssessment(
                unseen_categories=unseen_categories,
                strongly_out_of_distribution=(
                    ["quantity"] if strongly_ood else []
                ),
                outside_observed_range=(
                    ["quantity"] if outside_observed else []
                ),
                comparable_historical_rows=comparable_rows,
                insufficient_comparable_data=insufficient_comparable,
                interval_width=round(interval_width, 4),
                relative_interval_width=round(relative_interval_width, 4),
                excessively_wide_uncertainty=excessively_wide,
                triggered_reasons=triggered_reasons,
            ),
            unit="production hours",
            selected_model=str(self.metadata["selected_model"]),
            model_version=self.model_version,
            artifact_commitment_allowed=self.artifact_commitment_allowed,
            authorization_reason=self.authorization_reason,
            warnings=warnings,
        )

    def _unseen_categories(self, values: dict[str, str]) -> list[str]:
        return [
            feature
            for feature, value in values.items()
            if value not in self.calibration["known_categories"][feature]
        ]

    def _matching_group(self, values: dict[str, str]) -> dict[str, Any] | None:
        for group in self.calibration["comparable_groups"]:
            if group["categories"] == values:
                return group
        return None

    def _confidence_label(
        self,
        *,
        triggered_reasons: list[str],
        comparable_rows: int,
    ) -> str:
        if triggered_reasons:
            return "LOW"
        policy = self.calibration["guardrail_policy"]
        if (
            int(self.calibration["calibration_rows"])
            >= int(policy["high_confidence_minimum_calibration_rows"])
            and comparable_rows
            >= int(policy["high_confidence_minimum_comparable_rows"])
        ):
            return "HIGH"
        return "MEDIUM"


def _quantity_distribution_checks(
    quantity: float,
    reference: dict[str, float],
) -> tuple[bool, bool]:
    strongly_ood = (
        quantity < float(reference["strong_ood_lower_bound"])
        or quantity > float(reference["strong_ood_upper_bound"])
    )
    outside_observed = (
        quantity < float(reference["observed_min"])
        or quantity > float(reference["observed_max"])
    )
    return strongly_ood, outside_observed


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
