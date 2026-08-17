"""Small local, content-addressed dataset store for the MVP."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from ai.preprocessing.ingestion import IngestionResult, canonicalize_dataframe


class DatasetNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class StoredDataset:
    dataset_id: str
    frame: pd.DataFrame


class LocalDatasetStore:
    """Persist canonical CSVs so API restarts do not discard the latest upload."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def save(
        self,
        ingestion: IngestionResult,
        *,
        filename: str,
        audit: dict,
    ) -> str:
        canonical_text = ingestion.frame.to_csv(index=False, date_format="%Y-%m-%d")
        dataset_id = sha256(canonical_text.encode("utf-8")).hexdigest()[:16]
        csv_path = self.root / f"{dataset_id}.csv"
        metadata_path = self.root / f"{dataset_id}.metadata.json"
        _atomic_write(csv_path, canonical_text)
        _atomic_write(
            metadata_path,
            json.dumps(
                {
                    "dataset_id": dataset_id,
                    "filename": filename,
                    "row_count": len(ingestion.frame),
                    "mapping": ingestion.mapping,
                    "ignored_columns": ingestion.ignored_columns,
                    "audit": audit,
                },
                indent=2,
                default=str,
            ),
        )
        _atomic_write(self.root / "active_dataset.txt", dataset_id)
        return dataset_id

    def load(self, dataset_id: str | None = None) -> StoredDataset:
        resolved_id = dataset_id or self._active_dataset_id()
        if re.fullmatch(r"[0-9a-f]{16}", resolved_id) is None:
            raise DatasetNotFoundError("The dataset identifier is invalid.")
        csv_path = self.root / f"{resolved_id}.csv"
        if not csv_path.is_file():
            raise DatasetNotFoundError(
                f"Dataset '{resolved_id}' was not found. Upload production data before analyzing an order."
            )
        raw = pd.read_csv(csv_path)
        frame = canonicalize_dataframe(raw).frame
        return StoredDataset(resolved_id, frame)

    def _active_dataset_id(self) -> str:
        marker = self.root / "active_dataset.txt"
        if not marker.is_file() or not marker.read_text(encoding="utf-8").strip():
            raise DatasetNotFoundError("No production dataset is active. Upload production data first.")
        return marker.read_text(encoding="utf-8").strip()


def _atomic_write(path: Path, content: str) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
