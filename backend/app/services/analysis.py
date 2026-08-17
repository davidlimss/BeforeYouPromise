"""Orchestrate deterministic production state and requested-date feasibility."""

from __future__ import annotations

from datetime import date, datetime
from math import ceil
from zoneinfo import ZoneInfo

import pandas as pd

from backend.app.config.settings import Settings
from backend.app.schemas.orders import (
    AnalyzeOrderRequest,
    AnalyzeOrderResponse,
    DecisionStatus,
    DecisionSummary,
    RequestedScenario,
    TechnicalResult,
)
from optimizer.capacity import (
    ProductionJob,
    ProductionStateBuilder,
    ProductionStateError,
    production_hours_through,
)
from optimizer.scheduler import CPSatScheduler, ScheduleResult


class AnalyzeOrderService:
    """Return SAFE/NOT SAFE from supplied durations and hard constraints only."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.scheduler = CPSatScheduler(
            timeout_seconds=settings.solver_timeout_seconds,
            random_seed=settings.solver_random_seed,
        )
        self.state_builder = ProductionStateBuilder(settings.daily_capacity_hours)

    def analyze(self, frame: pd.DataFrame, request: AnalyzeOrderRequest) -> AnalyzeOrderResponse:
        planning_date = request.planning_date or datetime.now(
            ZoneInfo(self.settings.timezone_name)
        ).date()
        processing_hours = ceil(request.processing_time)

        try:
            state = self.state_builder.build(frame, planning_date=planning_date)
        except ProductionStateError as exc:
            return self._not_safe(
                planning_date=planning_date,
                workcenter=request.workcenter,
                processing_hours=processing_hours,
                result=ScheduleResult(
                    feasible=False,
                    solver_status="INVALID_PRODUCTION_STATE",
                    runtime_ms=0,
                    schedule=(),
                    objective_value=None,
                    best_objective_bound=None,
                    diagnostic=str(exc),
                ),
                reason=f"The current production state is incomplete: {exc}",
                affected_orders=[],
            )

        current_result = self.scheduler.solve(
            state.active_jobs,
            planning_date=planning_date,
            daily_capacity_hours=state.daily_capacity_hours,
        )
        if not current_result.feasible:
            return self._not_safe(
                planning_date=planning_date,
                workcenter=request.workcenter,
                processing_hours=processing_hours,
                result=current_result,
                reason=(
                    "The current production state cannot meet all existing committed due dates "
                    "even before the incoming order is added."
                ),
                affected_orders=[job.order_id for job in state.active_jobs],
            )

        incoming = ProductionJob(
            order_id=request.order_id,
            product_family=request.product_family,
            quantity=request.quantity,
            due_date=request.requested_due_date,
            workcenter=request.workcenter,
            processing_hours=processing_hours,
            release_date=max(request.release_date or planning_date, planning_date),
            priority=request.priority,
            is_incoming=True,
        )
        result = self.scheduler.solve(
            (*state.active_jobs, incoming),
            planning_date=planning_date,
            daily_capacity_hours=state.daily_capacity_hours,
        )

        if not result.feasible:
            affected_orders, reason = _capacity_conflict_explanation(
                state.active_jobs,
                incoming,
                planning_date,
                state.daily_capacity_hours,
                result,
            )
            return self._not_safe(
                planning_date=planning_date,
                workcenter=request.workcenter,
                processing_hours=processing_hours,
                result=result,
                reason=reason,
                affected_orders=affected_orders,
            )

        scheduled_incoming = next(job for job in result.schedule if job.is_incoming)
        return AnalyzeOrderResponse(
            status=DecisionStatus.SAFE_TO_PROMISE,
            feasibility="SAFE",
            summary=DecisionSummary(
                headline="Safe to Promise",
                reason=(
                    f"The supplied {processing_hours}-hour job fits on workcenter "
                    f"{request.workcenter} by {scheduled_incoming.completion_date}, while all "
                    "existing due dates remain protected."
                ),
            ),
            requested_scenario=RequestedScenario(
                feasible=True,
                workcenter=request.workcenter,
                processing_time_hours=processing_hours,
                expected_completion_date=date.fromisoformat(scheduled_incoming.completion_date),
                existing_commitments_safe=True,
            ),
            affected_orders=[],
            technical=_technical(result, planning_date, state.daily_capacity_hours),
        )

    def _not_safe(
        self,
        *,
        planning_date: date,
        workcenter: str,
        processing_hours: int,
        result: ScheduleResult,
        reason: str,
        affected_orders: list[str],
    ) -> AnalyzeOrderResponse:
        return AnalyzeOrderResponse(
            status=DecisionStatus.DONT_PROMISE_THIS_DATE,
            feasibility="NOT_SAFE",
            summary=DecisionSummary(headline="Don't Promise This Date", reason=reason),
            requested_scenario=RequestedScenario(
                feasible=False,
                workcenter=workcenter,
                processing_time_hours=processing_hours,
                existing_commitments_safe=False,
            ),
            affected_orders=affected_orders,
            technical=_technical(result, planning_date, self.settings.daily_capacity_hours),
        )


def _capacity_conflict_explanation(
    active_jobs: tuple[ProductionJob, ...],
    incoming: ProductionJob,
    planning_date: date,
    daily_capacity_hours: int,
    result: ScheduleResult,
) -> tuple[list[str], str]:
    constraining = [
        job
        for job in active_jobs
        if job.workcenter == incoming.workcenter and job.due_date <= incoming.due_date
    ]
    required = incoming.processing_hours + sum(job.processing_hours for job in constraining)
    available = production_hours_through(
        planning_date, incoming.due_date, daily_capacity_hours
    )
    if required > available:
        return (
            [job.order_id for job in constraining],
            (
                f"Workcenter {incoming.workcenter} needs {required} production hours for the "
                f"incoming order and commitments due no later than {incoming.due_date.isoformat()}, "
                f"but only {available} hours are available through that date."
            ),
        )
    return (
        [job.order_id for job in active_jobs if job.workcenter == incoming.workcenter],
        result.diagnostic
        or "The supplied release, workcenter-capacity, and due-date constraints conflict.",
    )


def _technical(
    result: ScheduleResult,
    planning_date: date,
    daily_capacity_hours: int,
) -> TechnicalResult:
    return TechnicalResult(
        solver_status=result.solver_status,
        solver_runtime_ms=result.runtime_ms,
        objective_value=result.objective_value,
        best_objective_bound=result.best_objective_bound,
        daily_capacity_hours=daily_capacity_hours,
        planning_date=planning_date,
    )
