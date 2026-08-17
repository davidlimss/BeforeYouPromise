from __future__ import annotations

from io import BytesIO

import pandas as pd
import pytest

from ai.preprocessing.ingestion import DataValidationError, read_operational_file


def test_indonesian_column_aliases_are_mapped() -> None:
    content = (
        "Nomor Pesanan,Jenis Produk,Jumlah,Tanggal Selesai,Mesin,Status,Waktu Proses\n"
        "P-1,A,25,2026-08-21,M1,proses,6\n"
    ).encode()

    result = read_operational_file("orders.csv", content)

    assert result.mapping["Jumlah"] == "quantity"
    assert result.mapping["Tanggal Selesai"] == "due_date"
    assert result.mapping["Mesin"] == "workcenter"
    assert result.frame.loc[0, "status"] == "active"


def test_xlsx_is_supported() -> None:
    frame = pd.DataFrame(
        [
            {
                "order_id": "P-1",
                "product_family": "A",
                "quantity": 25,
                "due_date": "2026-08-21",
                "workcenter": "M1",
                "status": "queued",
            }
        ]
    )
    buffer = BytesIO()
    frame.to_excel(buffer, index=False, engine="openpyxl")

    result = read_operational_file("orders.xlsx", buffer.getvalue())

    assert result.frame.loc[0, "order_id"] == "P-1"
    assert result.frame.loc[0, "due_date"].isoformat() == "2026-08-21"


def test_missing_required_column_has_human_readable_issue() -> None:
    content = b"order_id,product_family,quantity,due_date,status\nP-1,A,2,2026-08-21,active\n"

    with pytest.raises(DataValidationError) as captured:
        read_operational_file("orders.csv", content)

    issues = captured.value.issues
    assert any(issue.code == "MISSING_REQUIRED_COLUMN" for issue in issues)
    assert any(issue.column == "workcenter" for issue in issues)
