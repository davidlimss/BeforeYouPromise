"""FastAPI response contracts composed from transport-independent decision types."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from decision.contracts import (
    AlternativeScenario,
    AnalyzeOrderRequest,
    DecisionStatus,
    DecisionSummary,
    DurationPrediction,
    RequestedScenario,
    ScenarioPolicy,
    ScenarioType,
)

__all__ = [
    "AIAdvisoryResult",
    "AlternativeScenario",
    "AnalyzeOrderRequest",
    "AnalyzeOrderResponse",
    "DecisionStatus",
    "DecisionSummary",
    "DecisionTrace",
    "DurationPrediction",
    "RequestedScenario",
    "ScenarioPolicy",
    "ScenarioTraceResult",
    "ScenarioType",
    "TechnicalResult",
]


class AIAdvisoryResult(BaseModel):
    available: bool = False
    execution_mode: Literal["AI_ADVISORY"] = "AI_ADVISORY"
    support_status: Literal[
        "SUPPORTED",
        "UNSUPPORTED_SCHEMA",
        "UNKNOWN_ENVIRONMENT",
        "INSUFFICIENT_FEATURES",
        "MODEL_UNAVAILABLE",
    ]
    message: str
    environment_id: str | None = None
    predicted_plan_makespan: float | None = None
    upper_plan_makespan_bound: float | None = None
    target_name: str | None = None
    target_unit: str | None = None
    model_version: str | None = None
    authorization_status: str | None = None
    warnings: list[str] = Field(default_factory=list)
    latency_ms: float = Field(default=0, ge=0)
    artifact_hashes_verified: bool = False
    solver_observed_makespan: float | None = None
    solver_observed_makespan_unit: str | None = None
    ai_absolute_error: float | None = Field(default=None, ge=0)
    ai_upper_bound_contains_solver_result: bool | None = None
    agreement_class: Literal[
        "AI_BOUND_CONTAINS_SOLVER_RESULT",
        "AI_UNDER_ESTIMATES",
        "AI_OVER_ESTIMATES",
        "NOT_COMPARABLE",
        "AI_UNAVAILABLE",
    ]


class TechnicalResult(BaseModel):
    formulation_version: str = "cp-sat-production-feasibility-v2"
    solver_status: str | None = None
    solver_runtime_ms: int = Field(default=0, ge=0)
    baseline_solver_runtime_ms: int = Field(default=0, ge=0)
    total_runtime_ms: int = Field(default=0, ge=0)
    scenario_generation_runtime_ms: int = Field(default=0, ge=0)
    evaluated_scenarios: int = Field(default=0, ge=0)
    objective_value: float | None = None
    best_objective_bound: float | None = None
    daily_capacity_hours: int = Field(gt=0)
    overtime_hours_per_day: int = Field(default=0, ge=0)
    planning_date: date
    ai_advisory: AIAdvisoryResult
    full_decision_runtime_ms: float = Field(default=0, ge=0)


class ScenarioTraceResult(BaseModel):
    scenario_id: str
    scenario_type: str
    feasible: bool
    solver_status: str | None = None
    runtime_ms: int = Field(default=0, ge=0)
    rank: int | None = Field(default=None, ge=1)
    duration_predictions: list[DurationPrediction] = Field(default_factory=list)


class DecisionTrace(BaseModel):
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    input_data_version: str
    model_versions: list[str]
    predictions: list[DurationPrediction]
    confidence_result: str
    conservative_duration_policy: str
    requested_scenario: ScenarioTraceResult
    generated_scenarios: list[str]
    solver_results: list[ScenarioTraceResult]
    ranking_result: list[str]
    final_decision: DecisionStatus
    ai_advisory: AIAdvisoryResult


class AnalyzeOrderResponse(BaseModel):
    status: DecisionStatus
    feasibility: Literal["SAFE", "NOT_SAFE"]
    summary: DecisionSummary
    requested_scenario: RequestedScenario
    recommended_scenario: AlternativeScenario | None = None
    evaluated_scenarios: list[AlternativeScenario] = Field(default_factory=list)
    skipped_scenarios: list[str] = Field(default_factory=list)
    ranking_policy: list[str] = Field(default_factory=list)
    affected_orders: list[str]
    technical: TechnicalResult
    decision_trace: DecisionTrace
