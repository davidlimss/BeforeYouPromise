from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest
from fastapi.testclient import TestClient

from backend.app.config.settings import Settings
from backend.app.main import create_app


@pytest.fixture
def authorized_model_artifact(tmp_path: Path) -> Path:
    """Create an explicitly authorized test policy around the real trained artifacts."""

    source = Path("ai/artifacts/processing_time_v1")
    target = tmp_path / "authorized-model"
    shutil.copytree(source, target)
    decision_policy = {
        "automatic_commitment_allowed": True,
        "authorization_reason": "Authorized only inside deterministic integration tests.",
    }
    for filename in ("reproducibility_metadata.json", "uncertainty_calibration.json"):
        path = target / filename
        content = json.loads(path.read_text(encoding="utf-8"))
        content["decision_policy"] = decision_policy
        path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return target


@pytest.fixture
def client(tmp_path: Path, authorized_model_artifact: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "processed",
        model_artifact_dir=authorized_model_artifact,
        daily_capacity_hours=8,
        solver_timeout_seconds=2,
        solver_random_seed=42,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def restricted_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "restricted-processed",
        daily_capacity_hours=8,
        solver_timeout_seconds=2,
        solver_random_seed=42,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def demo_csv() -> bytes:
    return Path("data/demo/production_jobs.csv").read_bytes()
