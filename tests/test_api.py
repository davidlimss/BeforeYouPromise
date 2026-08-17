from __future__ import annotations

from fastapi.testclient import TestClient


def _upload(client: TestClient, demo_csv: bytes) -> str:
    response = client.post(
        "/api/v1/production-data",
        files={"file": ("production_jobs.csv", demo_csv, "text/csv")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["canonical_columns"] == [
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
    ]
    assert "audit" not in response.json()
    return response.json()["dataset_id"]


def test_upload_and_safe_analyze_order(client: TestClient, demo_csv: bytes) -> None:
    dataset_id = _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 500,
            "requested_due_date": "2026-08-21",
            "workcenter": "M1",
            "processing_time": 12,
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "SAFE_TO_PROMISE"
    assert body["feasibility"] == "SAFE"
    assert body["requested_scenario"]["feasible"] is True
    assert body["requested_scenario"]["existing_commitments_safe"] is True
    assert body["requested_scenario"]["processing_time_hours"] == 12
    assert body["technical"]["solver_status"] in {"OPTIMAL", "FEASIBLE"}


def test_unsafe_requested_date_identifies_constraining_order(
    client: TestClient, demo_csv: bytes
) -> None:
    dataset_id = _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 500,
            "requested_due_date": "2026-08-18",
            "workcenter": "M1",
            "processing_time": 12,
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "DONT_PROMISE_THIS_DATE"
    assert body["feasibility"] == "NOT_SAFE"
    assert body["requested_scenario"]["feasible"] is False
    assert body["affected_orders"] == ["ORD-1001"]
    assert "20 production hours" in body["summary"]["reason"]
    assert "16 hours" in body["summary"]["reason"]


def test_incoming_order_requires_explicit_deterministic_inputs(
    client: TestClient, demo_csv: bytes
) -> None:
    _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "product_family": "A",
            "quantity": 10,
            "requested_due_date": "2026-08-21",
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "INVALID_REQUEST"
    assert {detail["column"] for detail in body["details"]} >= {
        "workcenter",
        "processing_time",
    }


def test_api_validation_does_not_expose_traceback(client: TestClient) -> None:
    response = client.post(
        "/api/v1/production-data",
        files={"file": ("bad.txt", b"not a spreadsheet", "text/plain")},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_PRODUCTION_DATA"
    assert "traceback" not in response.text.casefold()


def test_missing_dataset_returns_stable_error_shape(client: TestClient) -> None:
    response = client.post(
        "/api/v1/analyze-order",
        json={
            "product_family": "A",
            "quantity": 10,
            "requested_due_date": "2026-08-21",
            "workcenter": "M1",
            "processing_time": 4,
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "DATASET_NOT_LOADED",
        "message": "No production dataset is active. Upload production data first.",
        "details": [],
    }
