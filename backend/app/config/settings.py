"""Environment-backed MVP configuration without hidden magic constants."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    model_artifact_dir: Path = Path("ai/artifacts/processing_time_v1")
    daily_capacity_hours: int = 8
    workday_start_hour: int = 8
    solver_timeout_seconds: float = 5.0
    solver_random_seed: int = 42
    maximum_upload_bytes: int = 10 * 1024 * 1024
    timezone_name: str = "Asia/Jakarta"

    def __post_init__(self) -> None:
        if self.daily_capacity_hours <= 0:
            raise ValueError("BYP_DAILY_CAPACITY_HOURS must be positive.")
        if not 0 <= self.workday_start_hour <= 23:
            raise ValueError("BYP_WORKDAY_START_HOUR must be between zero and 23.")
        if self.workday_start_hour + self.daily_capacity_hours > 24:
            raise ValueError("The regular production day cannot extend beyond midnight.")
        if self.solver_timeout_seconds <= 0:
            raise ValueError("BYP_SOLVER_TIMEOUT_SECONDS must be positive.")
        if self.maximum_upload_bytes <= 0:
            raise ValueError("BYP_MAXIMUM_UPLOAD_BYTES must be positive.")
        ZoneInfo(self.timezone_name)

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            data_dir=Path(os.getenv("BYP_DATA_DIR", "data/processed")),
            model_artifact_dir=Path(
                os.getenv("BYP_MODEL_ARTIFACT_DIR", "ai/artifacts/processing_time_v1")
            ),
            daily_capacity_hours=int(os.getenv("BYP_DAILY_CAPACITY_HOURS", "8")),
            workday_start_hour=int(os.getenv("BYP_WORKDAY_START_HOUR", "8")),
            solver_timeout_seconds=float(os.getenv("BYP_SOLVER_TIMEOUT_SECONDS", "5")),
            solver_random_seed=int(os.getenv("BYP_SOLVER_RANDOM_SEED", "42")),
            maximum_upload_bytes=int(os.getenv("BYP_MAXIMUM_UPLOAD_BYTES", str(10 * 1024 * 1024))),
            timezone_name=os.getenv("BYP_TIMEZONE", "Asia/Jakarta"),
        )
