"""CLI entry point for the offline Phase 2 comparison."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai.training.model_comparison import run_model_comparison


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
    arguments = parser.parse_args()
    summary = run_model_comparison(arguments.data, arguments.artifacts)
    print(json.dumps(summary.as_dict(), indent=2, default=str))


if __name__ == "__main__":
    main()
