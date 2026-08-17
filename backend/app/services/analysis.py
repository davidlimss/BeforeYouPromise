"""Integrate uncertainty-aware durations with protected CP-SAT production feasibility."""

from __future__ import annotations

from datetime import date, datetime
from math import ceil
from zoneinfo import ZoneInfo

import pandas as pd

from ai.inference.processing_time import ProcessingTimePredictor
from backend.app.config.settings import Settings
from backend.app.schemas.orders import (
    AnalyzeOrderRequest,
    AnalyzeOrderResponse,
    AlternativeScenario,
    DecisionStatus,
    DecisionSummary,
    DurationPrediction,
    RequestedScenario,
    TechnicalResult,
)
from backend.app.services.scenarios import (
    RANKING_POLICY,
    AlternativeScenarioGenerator,
)
from optimizer.capacity import (
    ProductionJob,
    ProductionStateBuilder,
    ProductionStateError,
    production_hours_through,
)
from optimizer.production_optimizer import (
    ProductionFeasibilityOptimizer,
    ProductionOptimizationResult,
)


class AnalyzeOrderService:
    """Protect current commitments before assessing one uncertainty-aware incoming job."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.optimizer = ProductionFeasibilityOptimizer(
            timeout_seconds=settings.solver_timeout_seconds,
            random_seed=settings.solver_random_seed,
        )
        self.state_builder = ProductionStateBuilder(settings.daily_capacity_hours)

    def analyze(self, frame: pd.DataFrame, request: AnalyzeOrderRequest) -> AnalyzeOrderResponse:
        planning_date = request.planning_date or datetime.now(
            ZoneInfo(self.settings.timezone_name)
        ).date()
        supported_workcenters = frozenset(
            frame["workcenter"].dropna().astype(str).unique()
        )
        resources = (
            request.workcenter,
            *(
                workcenter
                for workcenter in request.eligible_workcenters
                if workcenter in supported_workcenters
            ),
        )
        try:
            duration_by_resource, predictions, duration_source = self._durations(
                request, resources
            )
        except (FileNotFoundError, ValueError, KeyError) as exc:
            return self._response(
                request=request,
                planning_date=planning_date,
                result=_empty_result("PREDICTION_UNAVAILABLE", str(exc)),
                baseline_runtime_ms=0,
                duration_by_resource={},
                duration_source="ML_INTERVAL_UPPER_BOUND",
                predictions=[],
                reason=(
                    "No feasibility decision was made because uncertainty-aware processing-time "
                    f"inference failed: {exc}"
                ),
                affected_orders=[],
                existing_commitments_safe=False,
                decision_status=DecisionStatus.LOW_CONFIDENCE,
            )

        try:
            state = self.state_builder.build(frame, planning_date=planning_date)
        except ProductionStateError as exc:
            return self._response(
                request=request,
                planning_date=planning_date,
                result=_empty_result("INVALID_PRODUCTION_STATE", str(exc)),
                baseline_runtime_ms=0,
                duration_by_resource=duration_by_resource,
                duration_source=duration_source,
                predictions=predictions,
                reason=f"The current production state is incomplete: {exc}",
                affected_orders=[],
                existing_commitments_safe=False,
            )

        baseline = self.optimizer.solve(
            state.active_jobs,
            planning_date=planning_date,
            daily_capacity_hours=state.daily_capacity_hours,
            overtime_hours_per_day=request.overtime_hours_per_day,
            setup_time_hours=request.setup_time_hours,
            allow_incoming_tardiness=False,
            workday_start_hour=self.settings.workday_start_hour,
        )
        if not baseline.feasible:
            return self._response(
                request=request,
                planning_date=planning_date,
                result=baseline,
                baseline_runtime_ms=baseline.runtime_ms,
                duration_by_resource=duration_by_resource,
                duration_source=duration_source,
                predictions=predictions,
                reason=(
                    "The current production state cannot meet all existing committed due dates "
                    "even before the incoming order is added."
                ),
                affected_orders=sorted(job.order_id for job in state.active_jobs),
                existing_commitments_safe=False,
            )

        incoming = ProductionJob(
            order_id=request.order_id,
            product_family=request.product_family,
            quantity=request.quantity,
            due_date=request.requested_due_date,
            workcenter=request.workcenter,
            processing_hours=duration_by_resource[request.workcenter],
            release_date=max(request.release_date or planning_date, planning_date),
            priority=request.priority,
            is_incoming=True,
            setup_family=request.setup_family or request.product_family,
            eligible_workcenters=(request.workcenter,),
            processing_hours_by_workcenter=(
                (request.workcenter, duration_by_resource[request.workcenter]),
            ),
        )
        result = self.optimizer.solve(
            (*state.active_jobs, incoming),
            planning_date=planning_date,
            daily_capacity_hours=state.daily_capacity_hours,
            overtime_hours_per_day=request.overtime_hours_per_day,
            setup_time_hours=request.setup_time_hours,
            allow_incoming_tardiness=True,
            baseline_schedule=baseline.schedule,
            workday_start_hour=self.settings.workday_start_hour,
        )

        scheduled_incoming = next(
            (job for job in result.schedule if job.is_incoming), None
        )
        selected_prediction = next(
            (
                prediction
                for prediction in predictions
                if scheduled_incoming is not None
                and prediction.workcenter == scheduled_incoming.assigned_workcenter
            ),
            None,
        )
        low_confidence = (
            selected_prediction is not None
            and selected_prediction.confidence_label == "LOW"
        )
        prediction_requires_review = (
            selected_prediction is not None
            and not selected_prediction.automatic_commitment_allowed
        )
        if result.feasible and not prediction_requires_review:
            assigned = scheduled_incoming.assigned_workcenter if scheduled_incoming else request.workcenter
            duration = scheduled_incoming.processing_hours if scheduled_incoming else duration_by_resource[assigned]
            reason = (
                f"The {duration}-hour conservative job fits on workcenter {assigned} by "
                f"{scheduled_incoming.completion_time if scheduled_incoming else 'the requested date'}, "
                "with every existing due date protected."
            )
            return self._response(
                request=request,
                planning_date=planning_date,
                result=result,
                baseline_runtime_ms=baseline.runtime_ms,
                duration_by_resource=duration_by_resource,
                duration_source=duration_source,
                predictions=predictions,
                reason=reason,
                affected_orders=list(result.affected_job_ids),
                existing_commitments_safe=True,
            )

        if prediction_requires_review and result.feasible:
            reason = (
                "The conservative schedule is capacity-feasible, but the selected ML duration "
                + (
                    "has LOW confidence"
                    if low_confidence
                    else "comes from simulated demo calibration"
                )
                + " and requires manual review before any commitment."
            )
            return self._response(
                request=request,
                planning_date=planning_date,
                result=result,
                baseline_runtime_ms=baseline.runtime_ms,
                duration_by_resource=duration_by_resource,
                duration_source=duration_source,
                predictions=predictions,
                reason=reason,
                affected_orders=list(result.affected_job_ids),
                existing_commitments_safe=True,
                decision_status=DecisionStatus.LOW_CONFIDENCE,
            )

        affected_orders, reason = self._infeasibility_explanation(
            state.active_jobs,
            incoming,
            result,
            planning_date,
            request,
            scheduled_incoming.assigned_workcenter if scheduled_incoming else request.workcenter,
            scheduled_incoming.processing_hours
            if scheduled_incoming
            else duration_by_resource[request.workcenter],
        )
        requested_affected_orders = affected_orders
        requested_reason = reason
        generation = AlternativeScenarioGenerator(
            optimizer=self.optimizer,
            settings=self.settings,
            duration_resolver=lambda quantity, workcenters, supplied: self._durations_for(
                request=request,
                quantity=quantity,
                resources=workcenters,
                supplied_processing_time=supplied,
            ),
        ).generate(
            active_jobs=state.active_jobs,
            request=request,
            planning_date=planning_date,
            baseline=baseline,
            duration_by_resource=duration_by_resource,
            predictions=predictions,
            supported_workcenters=supported_workcenters,
        )
        recommended = generation.recommended
        if recommended is not None:
            decision_status = (
                DecisionStatus.PROMISE_WITH_CHANGES
                if recommended.automatic_commitment_allowed
                else DecisionStatus.LOW_CONFIDENCE
            )
            reason = (
                f"Recommended scenario #{recommended.rank}: {recommended.reason} "
                "The ranking first protects existing commitments, then compares customer "
                "service, tardiness, overtime, and configured extra cost."
            )
            if not recommended.automatic_commitment_allowed:
                reason += (
                    " Its duration evidence is not authorized for an automatic commitment, "
                    "so manual review is required."
                )
            affected_orders = recommended.affected_jobs
        else:
            decision_status = DecisionStatus.DONT_PROMISE_THIS_DATE
            reason = (
                f"{requested_reason} No protected alternative was feasible among the "
                f"{len(generation.evaluated)} scenarios evaluated within the configured bounds."
            )
        return self._response(
            request=request,
            planning_date=planning_date,
            result=result,
            baseline_runtime_ms=baseline.runtime_ms,
            duration_by_resource=duration_by_resource,
            duration_source=duration_source,
            predictions=predictions,
            reason=reason,
            affected_orders=affected_orders,
            requested_affected_orders=requested_affected_orders,
            requested_reason=requested_reason,
            existing_commitments_safe=result.schedule_found,
            decision_status=decision_status,
            recommended_scenario=recommended,
            evaluated_scenarios=generation.evaluated,
            skipped_scenarios=generation.skipped,
            scenario_generation_runtime_ms=generation.runtime_ms,
        )

    def _durations(
        self,
        request: AnalyzeOrderRequest,
        resources: tuple[str, ...],
    ) -> tuple[dict[str, int], list[DurationPrediction], str]:
        return self._durations_for(
            request=request,
            quantity=request.quantity,
            resources=resources,
            supplied_processing_time=request.processing_time,
        )

    def _durations_for(
        self,
        *,
        request: AnalyzeOrderRequest,
        quantity: float,
        resources: tuple[str, ...],
        supplied_processing_time: float | None,
    ) -> tuple[dict[str, int], list[DurationPrediction], str]:
        if supplied_processing_time is not None:
            duration = ceil(supplied_processing_time)
            return (
                {resource: duration for resource in resources},
                [],
                "SUPPLIED",
            )

        predictor = ProcessingTimePredictor(self.settings.model_artifact_dir)
        data_classification = str(
            predictor.metadata.get("data_classification", "UNCLASSIFIED")
        )
        durations: dict[str, int] = {}
        predictions: list[DurationPrediction] = []
        for resource in resources:
            prediction = predictor.predict(
                quantity=quantity,
                product_family=request.product_family,
                workcenter=resource,
            )
            schedule_duration = ceil(prediction.upper_bound)
            durations[resource] = schedule_duration
            predictions.append(
                DurationPrediction(
                    workcenter=resource,
                    data_classification=data_classification,
                    predicted_processing_time=prediction.predicted_processing_time,
                    lower_bound=prediction.lower_bound,
                    upper_bound=prediction.upper_bound,
                    nominal_coverage=prediction.nominal_coverage,
                    confidence_label=prediction.confidence_label,
                    schedule_duration_hours=schedule_duration,
                    low_confidence_fallback_required=(
                        prediction.low_confidence_fallback.required
                    ),
                    automatic_commitment_allowed=(
                        data_classification != "SIMULATED_DEMO"
                        and prediction.confidence_label != "LOW"
                    ),
                    warnings=prediction.warnings,
                )
            )
        return durations, predictions, "ML_INTERVAL_UPPER_BOUND"

    def _response(
        self,
        *,
        request: AnalyzeOrderRequest,
        planning_date: date,
        result: ProductionOptimizationResult,
        baseline_runtime_ms: int,
        duration_by_resource: dict[str, int],
        duration_source: str,
        predictions: list[DurationPrediction],
        reason: str,
        affected_orders: list[str],
        existing_commitments_safe: bool,
        requested_affected_orders: list[str] | None = None,
        requested_reason: str | None = None,
        decision_status: DecisionStatus | None = None,
        recommended_scenario: AlternativeScenario | None = None,
        evaluated_scenarios: list[AlternativeScenario] | None = None,
        skipped_scenarios: list[str] | None = None,
        scenario_generation_runtime_ms: int = 0,
    ) -> AnalyzeOrderResponse:
        scheduled_incoming = next(
            (job for job in result.schedule if job.is_incoming), None
        )
        technically_feasible = result.feasible
        resolved_status = decision_status or (
            DecisionStatus.SAFE_TO_PROMISE
            if technically_feasible
            else DecisionStatus.DONT_PROMISE_THIS_DATE
        )
        safe = resolved_status in {
            DecisionStatus.SAFE_TO_PROMISE,
            DecisionStatus.PROMISE_WITH_CHANGES,
        }
        assigned = (
            scheduled_incoming.assigned_workcenter
            if scheduled_incoming is not None
            else None
        )
        selected_duration = (
            scheduled_incoming.processing_hours
            if scheduled_incoming is not None
            else duration_by_resource.get(request.workcenter)
        )
        completion_time = (
            datetime.fromisoformat(scheduled_incoming.completion_time)
            if scheduled_incoming is not None
            else None
        )
        return AnalyzeOrderResponse(
            status=resolved_status,
            feasibility="SAFE" if safe else "NOT_SAFE",
            summary=DecisionSummary(
                headline={
                    DecisionStatus.SAFE_TO_PROMISE: "Safe to Promise",
                    DecisionStatus.PROMISE_WITH_CHANGES: "Promise with Changes",
                    DecisionStatus.DONT_PROMISE_THIS_DATE: "Don't Promise This Date",
                    DecisionStatus.LOW_CONFIDENCE: "Low Confidence — Manual Review Required",
                }[resolved_status],
                reason=reason,
            ),
            requested_scenario=RequestedScenario(
                feasible=technically_feasible,
                reason=requested_reason or reason,
                workcenter=request.workcenter,
                eligible_workcenters=list(request.resource_options()),
                assigned_workcenter=assigned,
                processing_time_hours=selected_duration,
                processing_time_source=duration_source,
                duration_predictions=predictions,
                expected_completion_date=(
                    completion_time.date() if completion_time is not None else None
                ),
                completion_time=completion_time,
                existing_commitments_safe=existing_commitments_safe,
                affected_jobs=(
                    requested_affected_orders
                    if requested_affected_orders is not None
                    else affected_orders
                ),
                tardiness_hours=result.tardiness_hours,
                overtime_hours=result.overtime_hours,
                setup_time_hours=request.setup_time_hours,
            ),
            recommended_scenario=recommended_scenario,
            evaluated_scenarios=evaluated_scenarios or [],
            skipped_scenarios=skipped_scenarios or [],
            ranking_policy=RANKING_POLICY if evaluated_scenarios else [],
            affected_orders=affected_orders,
            technical=TechnicalResult(
                solver_status=result.solver_status,
                solver_runtime_ms=result.runtime_ms,
                baseline_solver_runtime_ms=baseline_runtime_ms,
                total_runtime_ms=(
                    baseline_runtime_ms
                    + result.runtime_ms
                    + scenario_generation_runtime_ms
                ),
                scenario_generation_runtime_ms=scenario_generation_runtime_ms,
                evaluated_scenarios=len(evaluated_scenarios or []),
                objective_value=result.objective_value,
                best_objective_bound=result.best_objective_bound,
                daily_capacity_hours=self.settings.daily_capacity_hours,
                overtime_hours_per_day=request.overtime_hours_per_day,
                planning_date=planning_date,
            ),
        )

    def _infeasibility_explanation(
        self,
        active_jobs: tuple[ProductionJob, ...],
        incoming: ProductionJob,
        result: ProductionOptimizationResult,
        planning_date: date,
        request: AnalyzeOrderRequest,
        assigned_workcenter: str,
        processing_hours: int,
    ) -> tuple[list[str], str]:
        constraining = [
            job
            for job in active_jobs
            if job.workcenter == assigned_workcenter
            and job.due_date <= incoming.due_date
        ]
        if len(incoming.resource_options()) == 1 and request.setup_time_hours == 0:
            required = processing_hours + sum(job.processing_hours for job in constraining)
            available = production_hours_through(
                planning_date,
                incoming.due_date,
                self.settings.daily_capacity_hours + request.overtime_hours_per_day,
            )
            if required > available:
                return (
                    [job.order_id for job in constraining],
                    (
                        f"Workcenter {assigned_workcenter} needs {required} production hours for "
                        "the incoming order and commitments due no later than "
                        f"{incoming.due_date.isoformat()}, but only {available} hours are "
                        f"available through that date. Earliest protected completion is "
                        f"{next((job.completion_time for job in result.schedule if job.is_incoming), 'unknown')} "
                        f"with {result.tardiness_hours} tardy production hours."
                    ),
                )
        affected = list(result.affected_job_ids) or [
            job.order_id for job in active_jobs if job.workcenter == assigned_workcenter
        ]
        return (
            sorted(set(affected)),
            result.diagnostic
            or "The release, resource-capacity, setup, overtime, and due-date constraints conflict.",
        )


def _empty_result(status: str, diagnostic: str) -> ProductionOptimizationResult:
    return ProductionOptimizationResult(
        feasible=False,
        schedule_found=False,
        solver_status=status,
        runtime_ms=0,
        schedule=(),
        affected_job_ids=(),
        tardiness_hours=0,
        overtime_hours=0,
        objective_value=None,
        best_objective_bound=None,
        diagnostic=diagnostic,
    )
