from __future__ import annotations

import logging
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai.advisory.contracts import (
    AdvisoryEvidence,
    AgreementClass,
    CapacityEstimate,
    PlanRepresentation,
    SupportResult,
    SupportStatus,
    attach_solver_observation,
)
from ai.advisory.tremblet import (
    AdvisoryCapacityService,
    ExplicitTrembletPlanContext,
    TrembletEnvironmentAdapter,
    TrembletMakespanEstimator,
)
from ai.preprocessing.ingestion import read_operational_file
from backend.app.config.settings import Settings
from backend.app.services.analysis import AnalyzeOrderService
from decision.contracts import AnalyzeOrderRequest
from optimizer.capacity import ProductionState, ProductionStateBuilder

ENVIRONMENT = "setup_mt6_lot_1_5"
FEATURES = {f"Lot size for product {index}": 3.0 for index in range(6)}


@pytest.fixture(scope="module")
def tremblet_estimator() -> TrembletMakespanEstimator:
    return TrembletMakespanEstimator(
        context=ExplicitTrembletPlanContext(ENVIRONMENT, FEATURES)
    )


def _frame(demo_csv: bytes):
    return read_operational_file("production_jobs.csv", demo_csv).frame


def _request(*, due_date: date = date(2026, 8, 21)) -> AnalyzeOrderRequest:
    return AnalyzeOrderRequest(
        product_family="A",
        quantity=500,
        requested_due_date=due_date,
        workcenter="M1",
        planning_date=date(2026, 8, 17),
    )


def _state(demo_csv: bytes) -> ProductionState:
    return ProductionStateBuilder(8).build(
        _frame(demo_csv), planning_date=date(2026, 8, 17)
    )


def _settings(tmp_path: Path, model_artifact_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "processed",
        model_artifact_dir=model_artifact_dir,
        daily_capacity_hours=8,
        solver_timeout_seconds=2,
        solver_random_seed=42,
    )


def test_support_requires_explicit_known_environment_and_exact_features(
    demo_csv: bytes,
) -> None:
    state = _state(demo_csv)
    request = _request()
    adapter = TrembletEnvironmentAdapter()

    unsupported = adapter.supports(state, request, None)
    unknown = adapter.supports(
        state,
        request,
        ExplicitTrembletPlanContext("unknown-environment", FEATURES),
    )
    wrong_capability = adapter.supports(
        state,
        request,
        ExplicitTrembletPlanContext(
            ENVIRONMENT, FEATURES, capability_id="ARBITRARY_SPREADSHEET"
        ),
    )
    missing = adapter.supports(
        state,
        request,
        ExplicitTrembletPlanContext(ENVIRONMENT, dict(list(FEATURES.items())[:-1])),
    )
    extra = adapter.supports(
        state,
        request,
        ExplicitTrembletPlanContext(ENVIRONMENT, {**FEATURES, "invented": 1.0}),
    )

    assert unsupported.status is SupportStatus.UNKNOWN_ENVIRONMENT
    assert unknown.status is SupportStatus.UNKNOWN_ENVIRONMENT
    assert wrong_capability.status is SupportStatus.UNSUPPORTED_SCHEMA
    assert missing.status is SupportStatus.INSUFFICIENT_FEATURES
    assert extra.status is SupportStatus.UNSUPPORTED_SCHEMA


def test_tremblet_estimate_preserves_feature_order_target_unit_and_authorization(
    demo_csv: bytes,
    tremblet_estimator: TrembletMakespanEstimator,
) -> None:
    state = _state(demo_csv)
    request = _request()

    support = tremblet_estimator.supports(state, request)
    plan = tremblet_estimator.plan_representation(state, request)
    estimate = tremblet_estimator.estimate(plan)

    assert support.status is SupportStatus.SUPPORTED
    assert plan.feature_names == tuple(FEATURES)
    assert plan.feature_values == tuple(FEATURES.values())
    assert plan.target_name == "solver_found_plan_makespan"
    assert plan.target_unit == "native_fjsp_time_unit"
    assert estimate.upper_bound > estimate.point_estimate
    assert estimate.target_name == "solver_found_plan_makespan"
    assert estimate.target_unit == "native_fjsp_time_unit"
    assert estimate.authorization_status == "OFFLINE_BENCHMARK_ONLY"
    assert estimate.artifact_hashes_verified is True
    assert estimate.latency_ms >= 0
    assert not hasattr(estimate, "processing_time_hours")


def test_model_hash_mismatch_returns_model_unavailable(
    tmp_path: Path,
    demo_csv: bytes,
) -> None:
    model_root = tmp_path / "models"
    safety_root = tmp_path / "safety"
    shutil.copytree(
        Path("artifacts/benchmarks/tremblet") / ENVIRONMENT,
        model_root / ENVIRONMENT,
    )
    shutil.copytree(
        Path("artifacts/benchmarks/tremblet_safety") / ENVIRONMENT,
        safety_root / ENVIRONMENT,
    )
    model_path = model_root / ENVIRONMENT / "model.joblib"
    model_path.write_bytes(model_path.read_bytes() + b"tampered")
    estimator = TrembletMakespanEstimator(
        context=ExplicitTrembletPlanContext(ENVIRONMENT, FEATURES),
        model_artifact_root=model_root,
        safety_artifact_root=safety_root,
    )

    support = estimator.supports(_state(demo_csv), _request())

    assert support.status is SupportStatus.MODEL_UNAVAILABLE
    assert any("SHA-256" in warning for warning in support.warnings)


def test_arbitrary_canonical_spreadsheet_does_not_fabricate_advisory(
    tmp_path: Path,
    authorized_model_artifact: Path,
    demo_csv: bytes,
) -> None:
    response = AnalyzeOrderService(
        _settings(tmp_path, authorized_model_artifact)
    ).analyze(_frame(demo_csv), _request(), input_data_version="canonical-input")

    advisory = response.technical.ai_advisory
    assert response.status.value == "SAFE_TO_PROMISE"
    assert advisory.available is False
    assert advisory.support_status == "UNKNOWN_ENVIRONMENT"
    assert advisory.predicted_plan_makespan is None
    assert advisory.upper_plan_makespan_bound is None
    assert advisory.agreement_class == "AI_UNAVAILABLE"
    assert response.decision_trace.ai_advisory == advisory


def test_decision_state_is_invariant_with_supported_advisory_and_phase5_not_pruned(
    tmp_path: Path,
    authorized_model_artifact: Path,
    demo_csv: bytes,
    tremblet_estimator: TrembletMakespanEstimator,
) -> None:
    settings = _settings(tmp_path, authorized_model_artifact)
    frame = _frame(demo_csv)
    request = _request(due_date=date(2026, 8, 18))
    solver_only = AnalyzeOrderService(settings).analyze(
        frame, request, input_data_version="solver-only"
    )
    advisory = AnalyzeOrderService(
        settings,
        advisory_capacity_service=AdvisoryCapacityService(tremblet_estimator),
    ).analyze(frame, request, input_data_version="advisory")

    solver_signature = [
        (item.scenario_id, item.scenario_type, item.feasible, item.rank)
        for item in solver_only.evaluated_scenarios
    ]
    advisory_signature = [
        (item.scenario_id, item.scenario_type, item.feasible, item.rank)
        for item in advisory.evaluated_scenarios
    ]
    assert solver_only.status == advisory.status
    assert solver_only.feasibility == advisory.feasibility
    assert solver_only.recommended_scenario is not None
    assert advisory.recommended_scenario is not None
    assert (
        solver_only.recommended_scenario.scenario_id
        == advisory.recommended_scenario.scenario_id
    )
    assert solver_signature == advisory_signature
    assert len(advisory.decision_trace.solver_results) == 1 + len(
        advisory.evaluated_scenarios
    )
    assert advisory.technical.ai_advisory.available is True
    assert advisory.technical.ai_advisory.authorization_status == (
        "OFFLINE_BENCHMARK_ONLY"
    )
    assert advisory.technical.ai_advisory.target_unit == "native_fjsp_time_unit"
    assert advisory.technical.ai_advisory.solver_observed_makespan_unit == (
        "production_hour_slot"
    )
    assert advisory.technical.ai_advisory.agreement_class == "NOT_COMPARABLE"


class _StaticEstimator:
    def __init__(self, *, point: float, upper: float) -> None:
        self.point = point
        self.upper = upper

    def supports(self, production_state, incoming_order) -> SupportResult:
        del production_state, incoming_order
        return SupportResult(SupportStatus.SUPPORTED, "test support", "test")

    def plan_representation(self, production_state, incoming_order) -> PlanRepresentation:
        del production_state, incoming_order
        return PlanRepresentation(
            environment_id="test",
            feature_names=("load",),
            feature_values=(1.0,),
            target_name="solver_found_plan_makespan",
            target_unit="production_hour_slot",
            capability_id="TEST_ONLY",
        )

    def estimate(self, plan_representation: PlanRepresentation) -> CapacityEstimate:
        return CapacityEstimate(
            point_estimate=self.point,
            upper_bound=self.upper,
            target_name=plan_representation.target_name,
            target_unit=plan_representation.target_unit,
            confidence_or_support_status="TEST",
            environment_id="test",
            model_version="test-only",
            authorization_status="OFFLINE_BENCHMARK_ONLY",
            warnings=("test double",),
            latency_ms=0,
        )


@pytest.mark.parametrize(
    ("upper", "agreement"),
    [
        (0.0, "AI_UNDER_ESTIMATES"),
        (10_000.0, "AI_BOUND_CONTAINS_SOLVER_RESULT"),
    ],
)
def test_solver_result_overrides_advisory_agreement_without_changing_decision(
    upper: float,
    agreement: str,
    tmp_path: Path,
    authorized_model_artifact: Path,
    demo_csv: bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="backend.app.services.analysis")
    settings = _settings(tmp_path, authorized_model_artifact)
    frame = _frame(demo_csv)
    request = _request()
    solver_only = AnalyzeOrderService(settings).analyze(
        frame, request, input_data_version="solver-only"
    )
    with_advisory = AnalyzeOrderService(
        settings,
        advisory_capacity_service=AdvisoryCapacityService(
            _StaticEstimator(point=0.0, upper=upper)
        ),
    ).analyze(frame, request, input_data_version="advisory")

    assert with_advisory.status == solver_only.status
    assert with_advisory.requested_scenario.feasible == (
        solver_only.requested_scenario.feasible
    )
    assert with_advisory.technical.ai_advisory.agreement_class == agreement
    assert with_advisory.summary.reason == solver_only.summary.reason
    expected_log = (
        "Advisory AI disagrees with the authoritative solver observation"
        if agreement == "AI_UNDER_ESTIMATES"
        else "Advisory AI upper bound contains the authoritative solver observation"
    )
    assert expected_log in caplog.messages


def test_agreement_classifier_preserves_native_units() -> None:
    estimate = CapacityEstimate(
        point_estimate=10,
        upper_bound=12,
        target_name="solver_found_plan_makespan",
        target_unit="native_fjsp_time_unit",
        confidence_or_support_status="SUPPORTED",
        environment_id="test",
        model_version="test",
        authorization_status="OFFLINE_BENCHMARK_ONLY",
        warnings=(),
        latency_ms=1,
    )
    advisory = AdvisoryEvidence.from_estimate(estimate)

    under = attach_solver_observation(
        advisory, solver_observed_makespan=15, solver_unit="native_fjsp_time_unit"
    )
    contains = attach_solver_observation(
        advisory, solver_observed_makespan=11, solver_unit="native_fjsp_time_unit"
    )
    incomparable = attach_solver_observation(
        advisory, solver_observed_makespan=11, solver_unit="production_hour_slot"
    )

    assert under.agreement_class is AgreementClass.AI_UNDER_ESTIMATES
    assert under.ai_absolute_error == 5
    assert under.ai_upper_bound_contains_solver_result is False
    assert contains.agreement_class is AgreementClass.AI_BOUND_CONTAINS_SOLVER_RESULT
    assert contains.ai_upper_bound_contains_solver_result is True
    assert incomparable.agreement_class is AgreementClass.NOT_COMPARABLE
    assert incomparable.ai_absolute_error is None


def test_model_unavailable_degrades_without_interrupting_solver(
    tmp_path: Path,
    authorized_model_artifact: Path,
    demo_csv: bytes,
) -> None:
    settings = _settings(tmp_path, authorized_model_artifact)
    estimator = TrembletMakespanEstimator(
        context=ExplicitTrembletPlanContext(ENVIRONMENT, FEATURES),
        model_artifact_root=tmp_path / "missing-models",
        safety_artifact_root=tmp_path / "missing-safety",
    )
    response = AnalyzeOrderService(
        settings,
        advisory_capacity_service=AdvisoryCapacityService(estimator),
    ).analyze(_frame(demo_csv), _request(), input_data_version="missing-ai")

    assert response.status.value == "SAFE_TO_PROMISE"
    assert response.technical.solver_status in {"OPTIMAL", "FEASIBLE"}
    assert response.technical.ai_advisory.available is False
    assert response.technical.ai_advisory.support_status == "MODEL_UNAVAILABLE"
    assert response.technical.ai_advisory.agreement_class == "AI_UNAVAILABLE"


def test_latency_is_reported_separately(
    tmp_path: Path,
    authorized_model_artifact: Path,
    demo_csv: bytes,
) -> None:
    response = AnalyzeOrderService(
        _settings(tmp_path, authorized_model_artifact)
    ).analyze(_frame(demo_csv), _request(), input_data_version="latency")

    assert response.technical.ai_advisory.latency_ms >= 0
    assert response.technical.solver_runtime_ms >= 0
    assert response.technical.full_decision_runtime_ms >= 0
    assert response.technical.total_runtime_ms >= 0


def test_public_api_keeps_advisory_out_of_business_inputs_and_fields(
    client: TestClient,
    demo_csv: bytes,
) -> None:
    upload = client.post(
        "/api/v1/production-data",
        files={"file": ("production_jobs.csv", demo_csv, "text/csv")},
    )
    dataset_id = upload.json()["dataset_id"]
    payload = {
        "dataset_id": dataset_id,
        "product_family": "A",
        "quantity": 500,
        "requested_due_date": "2026-08-21",
        "workcenter": "M1",
        "planning_date": "2026-08-17",
    }

    response = client.post("/api/v1/analyze-order", json=payload)
    body = response.json()
    rejected_context = client.post(
        "/api/v1/analyze-order",
        json={**payload, "tremblet_environment": ENVIRONMENT},
    )

    assert response.status_code == 200
    assert "ai_advisory" not in body
    assert body["technical"]["ai_advisory"]["available"] is False
    assert body["decision_trace"]["ai_advisory"] == body["technical"]["ai_advisory"]
    assert rejected_context.status_code == 422
    assert rejected_context.json()["details"][0]["column"] == "tremblet_environment"


def test_frontend_keeps_capacity_intelligence_in_collapsed_technical_analysis(
    client: TestClient,
) -> None:
    script = client.get("/static/js/app.js").text

    assert '<details class="technical-details">' in script
    assert "Capacity intelligence" in script
    assert "Conservative plan estimate" in script
    assert "AI / schedule agreement" in script
    assert "Tremblet" not in script
    assert "${advisory.target_unit}" not in script
