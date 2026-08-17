"""Orchestrate baseline inference, production state, and CP-SAT feasibility."""

from __future__ import annotations

from datetime import date, datetime
from math import ceil
from zoneinfo import ZoneInfo

import pandas as pd

from ai.training.baseline import BaselinePrediction, ProcessingTimeBaseline
from backend.app.config.settings import Settings
from backend.app.schemas.orders import (
    AnalyzeOrderRequest,
    AnalyzeOrderResponse,
    ConfidenceResult,
    DecisionStatus,
    DecisionSummary,
    RequestedScenario,
    TechnicalResult,
)
from optimizer.capacity import ProductionJob, ProductionStateBuilder, production_hours_through
from optimizer.scheduler import CPSatScheduler, ScheduleResult


class AnalyzeOrderService:
    """Provide the first milestone: requested-date feasibility only."""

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
        historical = frame.loc[
            frame["status"].eq("completed") & frame["processing_time"].notna()
        ].copy()
        baseline = ProcessingTimeBaseline().fit(historical) if not historical.empty else None

        workcenter = request.workcenter or _infer_workcenter(frame, request.product_family)
        if workcenter is None:
            return self._low_confidence(
                planning_date,
                "No historical workcenter is available for this product family.",
                source="unavailable",
            )

        prediction: BaselinePrediction | None = None
        if request.processing_time is None:
            if baseline is None:
                return self._low_confidence(
                    planning_date,
                    "No completed jobs with processing time are available for a baseline estimate.",
                    source="unavailable",
                    workcenter=workcenter,
                )
            prediction = baseline.predict(request.product_family)
            if (
                prediction.used_global_fallback
                or prediction.comparable_jobs < self.settings.minimum_comparable_jobs
            ):
                return self._low_confidence(
                    planning_date,
                    "There are too few comparable completed jobs for this product family.",
                    source=prediction.strategy,
                    prediction=prediction.processing_time_hours,
                    comparable_jobs=prediction.comparable_jobs,
                    workcenter=workcenter,
                )
            processing_hours = prediction.processing_time_hours
            prediction_source = prediction.strategy
            comparable_jobs = prediction.comparable_jobs
        else:
            processing_hours = request.processing_time
            prediction_source = "provided_processing_time"
            comparable_jobs = 0

        def duration_predictor(product_family: str) -> tuple[float, str]:
            if baseline is None:
                raise ValueError("No baseline is available for missing active-job durations.")
            item = baseline.predict(product_family)
            if (
                item.used_global_fallback
                or item.comparable_jobs < self.settings.minimum_comparable_jobs
            ):
                raise ValueError(
                    f"Active jobs in product family '{product_family}' do not have enough comparable completed jobs."
                )
            return item.processing_time_hours, item.strategy

        try:
            state = self.state_builder.build(
                frame,
                planning_date=planning_date,
                duration_predictor=duration_predictor,
            )
        except ValueError as exc:
            return self._low_confidence(
                planning_date,
                str(exc),
                source=prediction_source,
                prediction=processing_hours,
                comparable_jobs=comparable_jobs,
                workcenter=workcenter,
            )

        current_result = self.scheduler.solve(
            state.active_jobs,
            planning_date=planning_date,
            daily_capacity_hours=state.daily_capacity_hours,
        )
        if not current_result.feasible:
            return self._infeasible_response(
                planning_date=planning_date,
                workcenter=workcenter,
                processing_hours=processing_hours,
                prediction_source=prediction_source,
                comparable_jobs=comparable_jobs,
                result=current_result,
                reason="The current production state cannot meet all existing committed due dates.",
                affected_orders=[job.order_id for job in state.active_jobs],
            )

        incoming = ProductionJob(
            order_id=request.order_id,
            product_family=request.product_family,
            quantity=request.quantity,
            due_date=request.requested_due_date,
            workcenter=workcenter,
            processing_hours=ceil(processing_hours),
            release_date=max(request.release_date or planning_date, planning_date),
            priority=request.priority,
            is_incoming=True,
            processing_time_source=prediction_source,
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
            return self._infeasible_response(
                planning_date=planning_date,
                workcenter=workcenter,
                processing_hours=processing_hours,
                prediction_source=prediction_source,
                comparable_jobs=comparable_jobs,
                result=result,
                reason=reason,
                affected_orders=affected_orders,
            )

        scheduled_incoming = next(job for job in result.schedule if job.is_incoming)
        return AnalyzeOrderResponse(
            status=DecisionStatus.SAFE_TO_PROMISE,
            summary=DecisionSummary(
                headline="Safe to Promise",
                reason=(
                    f"The order fits on workcenter {workcenter} by {scheduled_incoming.completion_date} "
                    "while all existing due dates remain protected."
                ),
            ),
            requested_scenario=RequestedScenario(
                feasible=True,
                workcenter=workcenter,
                processing_time_hours=ceil(processing_hours),
                expected_completion_date=date.fromisoformat(scheduled_incoming.completion_date),
                existing_commitments_safe=True,
            ),
            affected_orders=[],
            confidence=ConfidenceResult(
                level="HIGH",
                prediction=processing_hours,
                source=prediction_source,
                comparable_jobs=comparable_jobs,
                note=(
                    "Feasibility uses a provided duration."
                    if request.processing_time is not None
                    else "Feasibility uses the product-family median from completed jobs; uncertainty intervals are a later milestone."
                ),
            ),
            technical=_technical(result, planning_date, state.daily_capacity_hours),
        )

    def _low_confidence(
        self,
        planning_date: date,
        reason: str,
        *,
        source: str,
        prediction: float | None = None,
        comparable_jobs: int = 0,
        workcenter: str | None = None,
    ) -> AnalyzeOrderResponse:
        return AnalyzeOrderResponse(
            status=DecisionStatus.LOW_CONFIDENCE,
            summary=DecisionSummary(
                headline="Manual review recommended.",
                reason=reason,
            ),
            requested_scenario=RequestedScenario(
                feasible=None,
                workcenter=workcenter,
                processing_time_hours=prediction,
                existing_commitments_safe=None,
            ),
            affected_orders=[],
            confidence=ConfidenceResult(
                level="LOW",
                prediction=prediction,
                source=source,
                comparable_jobs=comparable_jobs,
                note="The system did not fabricate a feasibility decision from insufficient evidence.",
            ),
            technical=TechnicalResult(
                daily_capacity_hours=self.settings.daily_capacity_hours,
                planning_date=planning_date,
            ),
        )

    def _infeasible_response(
        self,
        *,
        planning_date: date,
        workcenter: str,
        processing_hours: float,
        prediction_source: str,
        comparable_jobs: int,
        result: ScheduleResult,
        reason: str,
        affected_orders: list[str],
    ) -> AnalyzeOrderResponse:
        return AnalyzeOrderResponse(
            status=DecisionStatus.DONT_PROMISE_THIS_DATE,
            summary=DecisionSummary(headline="Don't Promise This Date", reason=reason),
            requested_scenario=RequestedScenario(
                feasible=False,
                workcenter=workcenter,
                processing_time_hours=ceil(processing_hours),
                existing_commitments_safe=False,
            ),
            affected_orders=affected_orders,
            confidence=ConfidenceResult(
                level="HIGH",
                prediction=processing_hours,
                source=prediction_source,
                comparable_jobs=comparable_jobs,
                note="This result is a deterministic capacity infeasibility; uncertainty intervals are not implemented yet.",
            ),
            technical=_technical(result, planning_date, self.settings.daily_capacity_hours),
        )


def _infer_workcenter(frame: pd.DataFrame, product_family: str) -> str | None:
    matches = frame.loc[
        frame["product_family"].astype(str).eq(str(product_family)), "workcenter"
    ].dropna()
    if matches.empty:
        return None
    counts = matches.astype(str).value_counts()
    highest = counts.max()
    return sorted(counts[counts.eq(highest)].index)[0]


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
        ids = [job.order_id for job in constraining]
        reason = (
            f"Workcenter {incoming.workcenter} needs {required} production hours for the incoming order "
            f"and earlier commitments, but only {available} hours are available through "
            f"{incoming.due_date.isoformat()}."
        )
        return ids, reason
    return (
        [job.order_id for job in active_jobs if job.workcenter == incoming.workcenter],
        result.diagnostic
        or "The requested date conflicts with hard release, workcenter-capacity, or due-date constraints.",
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
