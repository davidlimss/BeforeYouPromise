"""CLI for an offline inference example; no API or UI integration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai.inference.processing_time import ProcessingTimePredictor


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quantity", type=float, required=True)
    parser.add_argument("--product-family", required=True)
    parser.add_argument("--workcenter", required=True)
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=Path("ai/artifacts/processing_time_v1"),
    )
    arguments = parser.parse_args()
    predictor = ProcessingTimePredictor(arguments.artifacts)
    prediction = predictor.predict(
        quantity=arguments.quantity,
        product_family=arguments.product_family,
        workcenter=arguments.workcenter,
    )
    print(json.dumps(prediction.as_dict(), indent=2))


if __name__ == "__main__":
    main()
