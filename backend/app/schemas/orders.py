"""Validated analyze-order API contract."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class DecisionStatus(StrEnum):
    SAFE_TO_PROMISE = "SAFE_TO_PROMISE"
    DONT_PROMISE_THIS_DATE = "DONT_PROMISE_THIS_DATE"


class AnalyzeOrderRequest(BaseModel):
    product_family: str = Field(min_length=1, max_length=100)
    quantity: float = Field(gt=0)
    requested_due_date: date
    workcenter: str = Field(min_length=1, max_length=100)
    processing_time: float = Field(gt=0)
    dataset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    order_id: str = Field(default="INCOMING-ORDER", min_length=1, max_length=100)
    release_date: date | None = None
    planning_date: date | None = None
    priority: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def validate_dates(self) -> "AnalyzeOrderRequest":
        if self.release_date is not None and self.requested_due_date < self.release_date:
            raise ValueError("requested_due_date cannot be before release_date")
        return self


class DecisionSummary(BaseModel):
    headline: str
    reason: str


class RequestedScenario(BaseModel):
    feasible: bool
    workcenter: str
    processing_time_hours: int = Field(gt=0)
    expected_completion_date: date | None = None
    existing_commitments_safe: bool


class TechnicalResult(BaseModel):
    formulation_version: str = "cp-sat-fixed-workcenter-v1"
    solver_status: str | None = None
    solver_runtime_ms: int = Field(default=0, ge=0)
    objective_value: float | None = None
    best_objective_bound: float | None = None
    daily_capacity_hours: int = Field(gt=0)
    planning_date: date


class AnalyzeOrderResponse(BaseModel):
    status: DecisionStatus
    feasibility: Literal["SAFE", "NOT_SAFE"]
    summary: DecisionSummary
    requested_scenario: RequestedScenario
    affected_orders: list[str]
    technical: TechnicalResult
