"""Validated Phase 5 production-feasibility and alternative-scenario API contract."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DecisionStatus(StrEnum):
    SAFE_TO_PROMISE = "SAFE_TO_PROMISE"
    PROMISE_WITH_CHANGES = "PROMISE_WITH_CHANGES"
    DONT_PROMISE_THIS_DATE = "DONT_PROMISE_THIS_DATE"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"


class ScenarioType(StrEnum):
    LATER_DEADLINE = "LATER_DEADLINE"
    OVERTIME = "OVERTIME"
    PARTIAL_DELIVERY = "PARTIAL_DELIVERY"
    RESOURCE_REASSIGNMENT = "RESOURCE_REASSIGNMENT"


class ScenarioPolicy(BaseModel):
    max_deadline_extension_days: int = Field(default=30, ge=1, le=90)
    max_overtime_hours_per_day: int = Field(default=2, ge=0, le=8)
    partial_delivery_fractions: list[float] = Field(
        default_factory=lambda: [0.75, 0.5, 0.25],
        min_length=1,
        max_length=10,
    )
    overtime_cost_per_hour: float = Field(default=0, ge=0)
    partial_delivery_fixed_cost: float = Field(default=0, ge=0)
    resource_reassignment_fixed_cost: float = Field(default=0, ge=0)
    resource_reassignment_cost_by_workcenter: dict[str, float] = Field(
        default_factory=dict,
        max_length=20,
    )

    @field_validator("partial_delivery_fractions")
    @classmethod
    def validate_partial_fractions(cls, values: list[float]) -> list[float]:
        if any(not 0 < value < 1 for value in values):
            raise ValueError("partial delivery fractions must be strictly between zero and one")
        if len(set(values)) != len(values):
            raise ValueError("partial delivery fractions cannot contain duplicates")
        if values != sorted(values, reverse=True):
            raise ValueError("partial delivery fractions must be in descending order")
        return values

    @field_validator("resource_reassignment_cost_by_workcenter")
    @classmethod
    def validate_resource_costs(cls, values: dict[str, float]) -> dict[str, float]:
        if any(not workcenter.strip() for workcenter in values):
            raise ValueError("resource reassignment cost keys cannot be blank")
        if any(cost < 0 for cost in values.values()):
            raise ValueError("resource reassignment costs cannot be negative")
        return {workcenter.strip(): cost for workcenter, cost in values.items()}


class AnalyzeOrderRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    product_family: str = Field(min_length=1, max_length=100)
    quantity: float = Field(gt=0)
    requested_due_date: date
    workcenter: str = Field(min_length=1, max_length=100)
    eligible_workcenters: list[str] = Field(default_factory=list, max_length=20)
    processing_time: float | None = Field(default=None, gt=0)
    setup_family: str | None = Field(default=None, max_length=100)
    setup_time_hours: int = Field(default=0, ge=0, le=24)
    overtime_hours_per_day: int = Field(default=0, ge=0, le=8)
    dataset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    order_id: str = Field(default="INCOMING-ORDER", min_length=1, max_length=100)
    release_date: date | None = None
    planning_date: date | None = None
    priority: int = Field(default=1, ge=1)
    scenario_policy: ScenarioPolicy = Field(default_factory=ScenarioPolicy)

    @field_validator("eligible_workcenters")
    @classmethod
    def validate_eligible_workcenters(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("eligible_workcenters cannot contain blank values")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("eligible_workcenters cannot contain duplicates")
        return cleaned

    @model_validator(mode="after")
    def validate_scenario(self) -> "AnalyzeOrderRequest":
        if self.release_date is not None and self.requested_due_date < self.release_date:
            raise ValueError("requested_due_date cannot be before release_date")
        if self.workcenter in self.eligible_workcenters:
            raise ValueError(
                "eligible_workcenters should list only alternatives to the primary workcenter"
            )
        return self

    def resource_options(self) -> tuple[str, ...]:
        return (self.workcenter, *self.eligible_workcenters)


class DecisionSummary(BaseModel):
    headline: str
    reason: str


class DurationPrediction(BaseModel):
    workcenter: str
    data_classification: str
    predicted_processing_time: float
    lower_bound: float
    upper_bound: float
    nominal_coverage: float
    confidence_label: str
    schedule_duration_hours: int = Field(gt=0)
    low_confidence_fallback_required: bool
    automatic_commitment_allowed: bool
    warnings: list[str]


class RequestedScenario(BaseModel):
    feasible: bool
    reason: str
    workcenter: str
    eligible_workcenters: list[str]
    assigned_workcenter: str | None = None
    processing_time_hours: int | None = Field(default=None, gt=0)
    processing_time_source: Literal["SUPPLIED", "ML_INTERVAL_UPPER_BOUND"]
    duration_predictions: list[DurationPrediction] = Field(default_factory=list)
    expected_completion_date: date | None = None
    completion_time: datetime | None = None
    existing_commitments_safe: bool
    affected_jobs: list[str] = Field(default_factory=list)
    tardiness_hours: int = Field(default=0, ge=0)
    overtime_hours: int = Field(default=0, ge=0)
    setup_time_hours: int = Field(default=0, ge=0)


class AlternativeScenario(BaseModel):
    scenario_id: str
    scenario_type: ScenarioType
    rank: int | None = Field(default=None, ge=1)
    feasible: bool
    automatic_commitment_allowed: bool
    existing_commitments_safe: bool
    reason: str
    changes: list[str]
    due_date: date
    assigned_workcenter: str | None = None
    on_time_quantity: float = Field(ge=0)
    total_quantity: float = Field(gt=0)
    on_time_quantity_ratio: float = Field(ge=0, le=1)
    completion_time: datetime | None = None
    first_delivery_quantity: float | None = Field(default=None, ge=0)
    first_delivery_time: datetime | None = None
    remaining_quantity: float | None = Field(default=None, ge=0)
    remaining_completion_time: datetime | None = None
    customer_tardiness_hours: int = Field(default=0, ge=0)
    overtime_hours: int = Field(default=0, ge=0)
    extra_cost: float = Field(default=0, ge=0)
    affected_jobs: list[str] = Field(default_factory=list)
    confidence_label: str | None = None
    solver_status: str
    runtime_ms: int = Field(ge=0)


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
