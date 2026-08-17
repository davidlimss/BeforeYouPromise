"""CLI for calibrating Phase 3 processing-time uncertainty artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai.training.uncertainty import calibrate_uncertainty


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
    summary = calibrate_uncertainty(arguments.data, arguments.artifacts)
    print(json.dumps(summary.as_dict(), indent=2))


if __name__ == "__main__":
    main()
