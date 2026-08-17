"""Load separate preprocessing/model artifacts and predict processing hours."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd


@dataclass(frozen=True)
class ProcessingTimePrediction:
    predicted_processing_time: float
    unit: str
    selected_model: str
    warnings: list[str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProcessingTimePredictor:
    """Small offline inference wrapper; it is intentionally not connected to FastAPI/UI."""

    def __init__(self, artifact_directory: Path) -> None:
        self.artifact_directory = artifact_directory
        self.model = joblib.load(artifact_directory / "best_model.joblib")
        self.preprocessor = joblib.load(artifact_directory / "preprocessing.joblib")
        self.feature_schema = _read_json(artifact_directory / "feature_schema.json")
        self.metadata = _read_json(artifact_directory / "reproducibility_metadata.json")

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

        features = pd.DataFrame(
            [
                {
                    "quantity": float(quantity),
                    "product_family": product_family.strip(),
                    "workcenter": workcenter.strip(),
                }
            ],
            columns=self.feature_schema["feature_order"],
        )
        transformed = self.preprocessor.transform(features)
        prediction = float(self.model.predict(transformed)[0])
        training_rows = int(self.metadata["eligible_completed_rows"])
        warnings = [
            f"Demo artifact trained on {training_rows} simulated jobs; manual review is required.",
            "No uncertainty interval or out-of-distribution guardrail is implemented yet.",
        ]
        if prediction <= 0:
            warnings.append("The raw estimate is non-positive and must not be used operationally.")
        return ProcessingTimePrediction(
            predicted_processing_time=round(prediction, 4),
            unit="production hours",
            selected_model=str(self.metadata["selected_model"]),
            warnings=warnings,
        )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
