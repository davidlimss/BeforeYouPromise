from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config.settings import Settings
from backend.app.main import create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "processed",
        daily_capacity_hours=8,
        solver_timeout_seconds=2,
        solver_random_seed=42,
        minimum_comparable_jobs=2,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def demo_csv() -> bytes:
    return Path("data/demo/production_jobs.csv").read_bytes()
