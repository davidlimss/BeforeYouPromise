"""Generate auditable baseline artifacts from the labelled simulated dataset."""

from __future__ import annotations

import json
from pathlib import Path

from ai.audit import audit_operational_data
from ai.preprocessing.ingestion import read_operational_file
from ai.training.baseline import evaluate_baselines

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    source = ROOT / "data" / "demo" / "production_jobs.csv"
    ingestion = read_operational_file(source.name, source.read_bytes())

    # Audit is intentionally completed before any estimator is fitted or evaluated.
    audit = audit_operational_data(
        ingestion.frame,
        source=source.relative_to(ROOT).as_posix(),
        data_classification="SIMULATED_DEMO",
        transformations=ingestion.transformations,
        ignored_columns=ingestion.ignored_columns,
    )
    reports = ROOT / "evaluation" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    _write_json(reports / "data_audit_demo.json", audit.as_dict())

    completed = ingestion.frame.loc[ingestion.frame["status"].eq("completed")]
    baseline = evaluate_baselines(completed)
    _write_json(reports / "baseline_demo.json", baseline)


def _write_json(path: Path, payload: dict) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as report_file:
        report_file.write(json.dumps(payload, indent=2) + "\n")


if __name__ == "__main__":
    main()
