"""Validated analyze-order API contract."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class DecisionStatus(StrEnum):
    SAFE_TO_PROMISE = "SAFE_TO_PROMISE"
    PROMISE_WITH_CHANGES = "PROMISE_WITH_CHANGES"
    DONT_PROMISE_THIS_DATE = "DONT_PROMISE_THIS_DATE"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"


class AnalyzeOrderRequest(BaseModel):
    product_family: str = Field(min_length=1, max_length=100)
    quantity: float = Field(gt=0)
    requested_due_date: date
    dataset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    order_id: str = Field(default="INCOMING-ORDER", min_length=1, max_length=100)
    workcenter: str | None = Field(default=None, min_length=1, max_length=100)
    processing_time: float | None = Field(default=None, gt=0)
    release_date: date | None = None
    planning_date: date | None = None
    priority: int = Field(default=1, ge=1)


class DecisionSummary(BaseModel):
    headline: str
    reason: str


class RequestedScenario(BaseModel):
    feasible: bool | None
    workcenter: str | None = None
    processing_time_hours: float | None = None
    expected_completion_date: date | None = None
    existing_commitments_safe: bool | None = None


class ConfidenceResult(BaseModel):
    level: Literal["HIGH", "LOW"]
    prediction: float | None = None
    source: str
    comparable_jobs: int = Field(default=0, ge=0)
    note: str


class TechnicalResult(BaseModel):
    model_version: str = "cp-sat-fixed-workcenter-v1"
    solver_status: str | None = None
    solver_runtime_ms: int = Field(default=0, ge=0)
    objective_value: float | None = None
    best_objective_bound: float | None = None
    daily_capacity_hours: int = Field(gt=0)
    planning_date: date


class AnalyzeOrderResponse(BaseModel):
    status: DecisionStatus
    summary: DecisionSummary
    requested_scenario: RequestedScenario
    affected_orders: list[str]
    confidence: ConfidenceResult
    technical: TechnicalResult
