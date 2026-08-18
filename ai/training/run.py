"""CLI entry point for the offline Phase 2 comparison."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai.training.model_comparison import ComparisonConfig, run_model_comparison


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("data/demo/historical_processing_times.csv"),
    )
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=Path("ai/artifacts/processing_time_v1"),
    )
    parser.add_argument("--data-classification", default="UNCLASSIFIED")
    parser.add_argument(
        "--authorize-automatic-commitment",
        action="store_true",
        help="Explicitly mark the trained model artifact as approved for automatic commitments.",
    )
    parser.add_argument(
        "--authorization-reason",
        default="The model artifact has not been explicitly approved for automatic commitments.",
    )
    arguments = parser.parse_args()
    summary = run_model_comparison(
        arguments.data,
        arguments.artifacts,
        config=ComparisonConfig(
            data_classification=arguments.data_classification,
            automatic_commitment_allowed=arguments.authorize_automatic_commitment,
            authorization_reason=arguments.authorization_reason,
        ),
    )
    print(json.dumps(summary.as_dict(), indent=2, default=str))


if __name__ == "__main__":
    main()
