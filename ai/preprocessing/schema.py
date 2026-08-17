"""Canonical production-data schema and company-column aliases."""

from __future__ import annotations

import re
import unicodedata

CANONICAL_COLUMNS: tuple[str, ...] = (
    "order_id",
    "product_family",
    "quantity",
    "due_date",
    "workcenter",
    "status",
    "processing_time",
    "release_date",
    "setup_family",
    "priority",
)

REQUIRED_COLUMNS: frozenset[str] = frozenset(
    {"order_id", "product_family", "quantity", "due_date", "workcenter", "status"}
)

COLUMN_ALIASES: dict[str, set[str]] = {
    "order_id": {
        "order id",
        "id order",
        "id pesanan",
        "no order",
        "nomor order",
        "nomor pesanan",
    },
    "product_family": {
        "product family",
        "family",
        "keluarga produk",
        "produk",
        "product",
        "jenis produk",
    },
    "quantity": {"quantity", "qty", "jumlah", "kuantitas", "jumlah pesanan"},
    "due_date": {
        "due date",
        "deadline",
        "tanggal selesai",
        "tanggal jatuh tempo",
        "target selesai",
    },
    "workcenter": {
        "workcenter",
        "work center",
        "mesin",
        "machine",
        "stasiun kerja",
        "pusat kerja",
    },
    "status": {"status", "production status", "status produksi", "status order"},
    "processing_time": {
        "processing time",
        "processing hours",
        "duration",
        "durasi",
        "waktu proses",
        "jam proses",
    },
    "release_date": {
        "release date",
        "tanggal rilis",
        "tanggal mulai",
        "ready date",
    },
    "setup_family": {"setup family", "keluarga setup", "setup", "jenis setup"},
    "priority": {"priority", "prioritas", "order priority"},
}

STATUS_ALIASES: dict[str, str] = {
    "active": "active",
    "aktif": "active",
    "in progress": "active",
    "in_progress": "active",
    "proses": "active",
    "queued": "queued",
    "queue": "queued",
    "antri": "queued",
    "released": "released",
    "rilis": "released",
    "pending": "pending",
    "menunggu": "pending",
    "completed": "completed",
    "complete": "completed",
    "done": "completed",
    "selesai": "completed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "batal": "cancelled",
}

ACTIVE_STATUSES: frozenset[str] = frozenset({"active", "queued", "released", "pending"})


def normalize_label(value: object) -> str:
    """Normalize a company-provided label for stable alias matching."""

    text = unicodedata.normalize("NFKD", str(value)).casefold().strip()
    text = "".join(character for character in text if not unicodedata.combining(character))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


ALIAS_TO_CANONICAL: dict[str, str] = {
    normalize_label(alias): canonical
    for canonical, aliases in COLUMN_ALIASES.items()
    for alias in aliases | {canonical}
}
