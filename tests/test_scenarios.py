from __future__ import annotations

from fastapi.testclient import TestClient


def _upload(client: TestClient, content: bytes, filename: str = "jobs.csv") -> str:
    response = client.post(
        "/api/v1/production-data",
        files={"file": (filename, content, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset_id"]


def _unsafe_request(dataset_id: str) -> dict[str, object]:
    return {
        "dataset_id": dataset_id,
        "product_family": "A",
        "quantity": 500,
        "requested_due_date": "2026-08-18",
        "workcenter": "M1",
        "planning_date": "2026-08-17",
    }


def test_all_evidence_backed_scenario_types_are_ranked_deterministically(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "product_family": "B",
        "quantity": 400,
        "eligible_workcenters": ["M2"],
    }

    first = client.post("/api/v1/analyze-order", json=payload).json()
    second = client.post("/api/v1/analyze-order", json=payload).json()

    first_signature = [
        (
            scenario["scenario_id"],
            scenario["scenario_type"],
            scenario["rank"],
            scenario["feasible"],
        )
        for scenario in first["evaluated_scenarios"]
    ]
    second_signature = [
        (
            scenario["scenario_id"],
            scenario["scenario_type"],
            scenario["rank"],
            scenario["feasible"],
        )
        for scenario in second["evaluated_scenarios"]
    ]

    assert first_signature == second_signature
    assert {item[1] for item in first_signature} == {
        "LATER_DEADLINE",
        "OVERTIME",
        "PARTIAL_DELIVERY",
        "RESOURCE_REASSIGNMENT",
    }
    assert first["recommended_scenario"]["scenario_type"] == "RESOURCE_REASSIGNMENT"
    assert first["recommended_scenario"]["rank"] == 1
    assert first["recommended_scenario"]["on_time_quantity_ratio"] == 1
    assert first["recommended_scenario"]["overtime_hours"] == 0
    assert first["status"] == "PROMISE_WITH_CHANGES"
    assert {
        scenario["scenario_id"]
        for scenario in first["evaluated_scenarios"]
        if scenario["scenario_type"] == "PARTIAL_DELIVERY"
    } == {"partial-delivery-0.75", "partial-delivery-0.5", "partial-delivery-0.25"}


def test_later_deadline_is_selected_when_other_levers_are_not_feasible(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "scenario_policy": {
            "max_deadline_extension_days": 3,
            "max_overtime_hours_per_day": 0,
            "partial_delivery_fractions": [0.9],
        },
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()

    assert body["status"] == "PROMISE_WITH_CHANGES"
    assert body["recommended_scenario"]["scenario_type"] == "LATER_DEADLINE"
    assert body["recommended_scenario"]["due_date"] == "2026-08-19"
    assert any("OVERTIME was not evaluated" in item for item in body["skipped_scenarios"])


def test_partial_delivery_outranks_a_later_full_delivery_by_customer_closeness(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "scenario_policy": {
            "max_deadline_extension_days": 3,
            "max_overtime_hours_per_day": 0,
            "partial_delivery_fractions": [0.5],
            "partial_delivery_fixed_cost": 25,
        },
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()
    recommended = body["recommended_scenario"]

    assert recommended["scenario_type"] == "PARTIAL_DELIVERY"
    assert recommended["first_delivery_quantity"] == 250
    assert recommended["remaining_quantity"] == 250
    assert recommended["first_delivery_time"] <= "2026-08-18T23:59:59"
    assert recommended["remaining_completion_time"] is not None
    assert recommended["on_time_quantity_ratio"] == 0.5
    assert recommended["extra_cost"] == 25


def test_overtime_is_preferred_when_it_preserves_the_full_requested_delivery(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "quantity": 400,
        "scenario_policy": {
            "max_deadline_extension_days": 3,
            "max_overtime_hours_per_day": 2,
            "partial_delivery_fractions": [0.75, 0.5],
        },
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()

    assert body["requested_scenario"]["feasible"] is False
    assert body["status"] == "PROMISE_WITH_CHANGES"
    assert body["recommended_scenario"]["scenario_type"] == "OVERTIME"
    assert body["recommended_scenario"]["on_time_quantity_ratio"] == 1
    assert body["recommended_scenario"]["overtime_hours"] > 0


def test_partial_splits_recompute_model_duration_for_each_quantity(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    body = client.post(
        "/api/v1/analyze-order",
        json={
            **_unsafe_request(dataset_id),
            "scenario_policy": {
                "max_deadline_extension_days": 1,
                "max_overtime_hours_per_day": 0,
                "partial_delivery_fractions": [0.75, 0.5],
            },
        },
    ).json()

    partials = {
        scenario["scenario_id"]: scenario
        for scenario in body["evaluated_scenarios"]
        if scenario["scenario_type"] == "PARTIAL_DELIVERY"
    }
    assert {
        prediction["quantity"]
        for scenario in partials.values()
        for prediction in scenario["duration_predictions"]
    } == {125, 250, 375}
    assert len(body["decision_trace"]["predictions"]) > len(
        body["requested_scenario"]["duration_predictions"]
    )


def test_no_feasible_alternative_returns_dont_promise(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "quantity": 2000,
        "scenario_policy": {
            "max_deadline_extension_days": 1,
            "max_overtime_hours_per_day": 0,
            "partial_delivery_fractions": [0.9],
        },
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()

    assert body["status"] == "DONT_PROMISE_THIS_DATE"
    assert body["feasibility"] == "NOT_SAFE"
    assert body["recommended_scenario"] is None
    assert all(scenario["rank"] is None for scenario in body["evaluated_scenarios"])
    assert all(scenario["reason"] for scenario in body["evaluated_scenarios"])
    assert "No protected alternative was feasible" in body["summary"]["reason"]


def test_feasible_alternative_with_unapproved_ml_evidence_is_low_confidence(
    restricted_client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(restricted_client, demo_csv)
    payload = _unsafe_request(dataset_id)

    body = restricted_client.post("/api/v1/analyze-order", json=payload).json()

    assert body["recommended_scenario"] is not None
    assert body["recommended_scenario"]["feasible"] is True
    assert body["recommended_scenario"]["automatic_commitment_allowed"] is False
    assert body["status"] == "LOW_CONFIDENCE"
    assert body["feasibility"] == "NOT_SAFE"
    assert "manual review is required" in body["summary"]["reason"]


def test_resource_reassignment_is_skipped_without_input_evidence(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)

    body = client.post(
        "/api/v1/analyze-order",
        json=_unsafe_request(dataset_id),
    ).json()

    assert not any(
        scenario["scenario_type"] == "RESOURCE_REASSIGNMENT"
        for scenario in body["evaluated_scenarios"]
    )
    assert any(
        "no eligible_workcenters" in reason for reason in body["skipped_scenarios"]
    )


def test_resource_reassignment_requires_workcenter_in_uploaded_data(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "eligible_workcenters": ["M404"],
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()

    assert not any(
        scenario["scenario_type"] == "RESOURCE_REASSIGNMENT"
        for scenario in body["evaluated_scenarios"]
    )
    assert any(
        "M404" in reason and "uploaded production data" in reason
        for reason in body["skipped_scenarios"]
    )
    assert {
        prediction["workcenter"]
        for prediction in body["requested_scenario"]["duration_predictions"]
    } == {"M1"}


def test_resource_cost_breaks_an_otherwise_equal_reassignment_tie(
    client: TestClient,
) -> None:
    resource_csv = b"""order_id,product_family,quantity,due_date,workcenter,status,processing_time,release_date,setup_family,priority
EXISTING-M1,A,100,2026-08-17,M1,active,8,2026-08-17,A,1
KNOWN-M2,A,1,2026-08-16,M2,completed,1,2026-08-16,A,1
KNOWN-M3,A,1,2026-08-16,M3,completed,1,2026-08-16,A,1
"""
    dataset_id = _upload(client, resource_csv)
    payload = {
        "dataset_id": dataset_id,
        "product_family": "A",
        "quantity": 100,
        "requested_due_date": "2026-08-17",
        "workcenter": "M1",
        "eligible_workcenters": ["M2", "M3"],
        "planning_date": "2026-08-17",
        "scenario_policy": {
            "max_deadline_extension_days": 1,
            "max_overtime_hours_per_day": 0,
            "partial_delivery_fractions": [0.5],
            "resource_reassignment_cost_by_workcenter": {"M2": 100, "M3": 10},
        },
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()
    alternatives = {
        scenario["assigned_workcenter"]: scenario
        for scenario in body["evaluated_scenarios"]
        if scenario["scenario_type"] == "RESOURCE_REASSIGNMENT"
    }

    assert body["recommended_scenario"]["assigned_workcenter"] == "M3"
    assert body["recommended_scenario"]["extra_cost"] == 10
    assert alternatives["M3"]["rank"] == 1
    assert alternatives["M2"]["rank"] == 2


def test_requested_safe_scenario_does_not_generate_alternatives(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    dataset_id = _upload(client, demo_csv)
    payload = {
        **_unsafe_request(dataset_id),
        "requested_due_date": "2026-08-21",
    }

    body = client.post("/api/v1/analyze-order", json=payload).json()

    assert body["status"] == "SAFE_TO_PROMISE"
    assert body["evaluated_scenarios"] == []
    assert body["recommended_scenario"] is None
    assert body["ranking_policy"] == []
