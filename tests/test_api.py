from __future__ import annotations

from fastapi.testclient import TestClient


def _upload(client: TestClient, demo_csv: bytes) -> str:
    response = client.post(
        "/api/v1/production-data",
        files={"file": ("production_jobs.csv", demo_csv, "text/csv")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["active_order_count"] == 3
    assert response.json()["workcenters"] == ["M1", "M2"]
    assert response.json()["product_families"] == ["A", "B"]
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
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "SAFE_TO_PROMISE"
    assert body["feasibility"] == "SAFE"
    assert body["requested_scenario"]["feasible"] is True
    assert body["requested_scenario"]["existing_commitments_safe"] is True
    assert body["requested_scenario"]["processing_time_hours"] == 14
    assert body["requested_scenario"]["processing_time_source"] == "ML_INTERVAL_UPPER_BOUND"
    assert body["technical"]["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    trace = body["decision_trace"]
    assert len(trace["request_id"]) == 32
    assert trace["input_data_version"] == dataset_id
    assert trace["model_versions"]
    assert trace["predictions"] == body["requested_scenario"]["duration_predictions"]
    assert trace["confidence_result"] == "MEDIUM"
    assert trace["conservative_duration_policy"] == "CEIL_INTERVAL_UPPER_BOUND_HOURS"
    assert trace["requested_scenario"]["scenario_id"] == "requested"
    assert trace["generated_scenarios"] == []
    assert trace["ranking_result"] == []
    assert trace["final_decision"] == "SAFE_TO_PROMISE"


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
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "PROMISE_WITH_CHANGES"
    assert body["feasibility"] == "SAFE"
    assert body["requested_scenario"]["feasible"] is False
    assert body["requested_scenario"]["completion_time"] == "2026-08-19T14:00:00"
    assert body["requested_scenario"]["tardiness_hours"] == 6
    assert body["requested_scenario"]["overtime_hours"] == 0
    assert body["requested_scenario"]["affected_jobs"] == ["ORD-1001"]
    assert "22 production hours" in body["requested_scenario"]["reason"]
    assert "16 hours" in body["requested_scenario"]["reason"]
    assert body["recommended_scenario"]["scenario_type"] == "PARTIAL_DELIVERY"
    assert body["recommended_scenario"]["rank"] == 1
    assert body["recommended_scenario"]["feasible"] is True
    assert body["evaluated_scenarios"]
    assert body["ranking_policy"]
    trace = body["decision_trace"]
    assert trace["generated_scenarios"] == [
        scenario["scenario_id"] for scenario in body["evaluated_scenarios"]
    ]
    assert {result["scenario_id"] for result in trace["solver_results"]} == {
        "requested",
        *trace["generated_scenarios"],
    }
    assert trace["ranking_result"] == [
        scenario["scenario_id"]
        for scenario in sorted(
            (item for item in body["evaluated_scenarios"] if item["rank"] is not None),
            key=lambda item: item["rank"],
        )
    ]
    assert trace["final_decision"] == body["status"]


def test_incoming_order_requires_a_primary_workcenter(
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
    assert {detail["column"] for detail in body["details"]} >= {"workcenter"}


def test_artifact_policy_can_block_automatic_promise(
    restricted_client: TestClient, demo_csv: bytes
) -> None:
    dataset_id = _upload(restricted_client, demo_csv)

    response = restricted_client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 480,
            "requested_due_date": "2026-08-25",
            "workcenter": "M1",
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    scenario = body["requested_scenario"]
    assert body["status"] == "LOW_CONFIDENCE"
    assert body["feasibility"] == "NOT_SAFE"
    assert scenario["feasible"] is True
    assert scenario["processing_time_source"] == "ML_INTERVAL_UPPER_BOUND"
    assert scenario["processing_time_hours"] == 13
    assert scenario["assigned_workcenter"] == "M1"
    assert scenario["completion_time"] is not None
    assert scenario["tardiness_hours"] == 0
    assert scenario["overtime_hours"] == 0
    prediction = scenario["duration_predictions"][0]
    assert prediction["predicted_processing_time"] == 11.8327
    assert prediction["lower_bound"] == 11.0977
    assert prediction["upper_bound"] == 12.5677
    assert prediction["confidence_label"] == "MEDIUM"
    assert prediction["data_classification"] == "SIMULATED_DEMO"
    assert prediction["artifact_commitment_allowed"] is False
    assert prediction["automatic_commitment_allowed"] is False
    assert "capacity-feasible" in body["summary"]["reason"]
    assert body["technical"]["total_runtime_ms"] >= 0


def test_low_confidence_ml_duration_blocks_automatic_promise(
    client: TestClient, demo_csv: bytes
) -> None:
    dataset_id = _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 400,
            "requested_due_date": "2026-08-25",
            "workcenter": "M2",
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    scenario = body["requested_scenario"]
    assert scenario["feasible"] is True
    assert scenario["existing_commitments_safe"] is True
    assert scenario["duration_predictions"][0]["confidence_label"] == "LOW"
    assert scenario["duration_predictions"][0]["low_confidence_fallback_required"] is True
    assert body["status"] == "LOW_CONFIDENCE"
    assert body["feasibility"] == "NOT_SAFE"
    assert "manual review" in body["summary"]["reason"]


def test_optional_overtime_is_reported_and_protects_existing_due_dates(
    client: TestClient, demo_csv: bytes
) -> None:
    dataset_id = _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 400,
            "requested_due_date": "2026-08-18",
            "workcenter": "M1",
            "planning_date": "2026-08-17",
            "overtime_hours_per_day": 2,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested_scenario"]["feasible"] is True
    assert body["requested_scenario"]["existing_commitments_safe"] is True
    assert body["requested_scenario"]["tardiness_hours"] == 0
    assert body["requested_scenario"]["overtime_hours"] == 7
    assert body["technical"]["overtime_hours_per_day"] == 2


def test_eligible_workcenter_is_selected_without_breaking_existing_commitments(
    client: TestClient, demo_csv: bytes
) -> None:
    resource_csv = b"""order_id,product_family,quantity,due_date,workcenter,status,processing_time,release_date,setup_family,priority
EXISTING-M1,A,100,2026-08-17,M1,active,8,2026-08-17,A,1
KNOWN-M2,A,1,2026-08-16,M2,completed,1,2026-08-16,A,1
"""
    upload = client.post(
        "/api/v1/production-data",
        files={"file": ("resource_jobs.csv", resource_csv, "text/csv")},
    )
    assert upload.status_code == 201, upload.text
    dataset_id = upload.json()["dataset_id"]

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "B",
            "quantity": 300,
            "requested_due_date": "2026-08-17",
            "workcenter": "M1",
            "eligible_workcenters": ["M2"],
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested_scenario"]["feasible"] is False
    assert body["status"] == "PROMISE_WITH_CHANGES"
    scenario = body["recommended_scenario"]
    assert scenario["scenario_type"] == "RESOURCE_REASSIGNMENT"
    assert scenario["assigned_workcenter"] == "M2"
    assert scenario["existing_commitments_safe"] is True
    assert scenario["confidence_label"] == "MEDIUM"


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
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "DATASET_NOT_LOADED",
        "message": "No production dataset is active. Upload production data first.",
        "details": [],
    }


def test_manual_duration_bypass_is_rejected(
    client: TestClient, demo_csv: bytes
) -> None:
    dataset_id = _upload(client, demo_csv)

    response = client.post(
        "/api/v1/analyze-order",
        json={
            "dataset_id": dataset_id,
            "product_family": "A",
            "quantity": 500,
            "requested_due_date": "2026-08-21",
            "workcenter": "M1",
            "processing_time": 1,
            "planning_date": "2026-08-17",
        },
    )

    assert response.status_code == 422
    assert response.json()["details"] == [
        {
            "code": "INVALID_REQUEST_FIELD",
            "message": "Extra inputs are not permitted",
            "column": "processing_time",
        }
    ]
