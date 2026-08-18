"""Integrate uncertainty-aware durations with protected CP-SAT production feasibility."""

from __future__ import annotations

import logging
from datetime import date, datetime
from math import ceil
from time import perf_counter
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd

from ai.advisory.contracts import (
    AdvisoryEvidence,
    AgreementClass,
    SupportResult,
    SupportStatus,
    attach_solver_observation,
)
from ai.advisory.tremblet import AdvisoryCapacityService
from ai.inference.processing_time import ProcessingTimePredictor
from backend.app.config.settings import Settings
from backend.app.schemas.orders import (
    AIAdvisoryResult,
    AlternativeScenario,
    AnalyzeOrderRequest,
    AnalyzeOrderResponse,
    DecisionStatus,
    DecisionSummary,
    DecisionTrace,
    DurationPrediction,
    RequestedScenario,
    ScenarioTraceResult,
    TechnicalResult,
)
from decision.policy import (
    is_safe_decision,
    resolve_alternative_scenarios,
    resolve_requested_scenario,
    status_headline,
)
from decision.scenarios import (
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

logger = logging.getLogger(__name__)


class AnalyzeOrderService:
    """Protect current commitments before assessing one uncertainty-aware incoming job."""

    def __init__(
        self,
        settings: Settings,
        *,
        advisory_capacity_service: AdvisoryCapacityService | None = None,
    ) -> None:
        self.settings = settings
        self.optimizer = ProductionFeasibilityOptimizer(
            timeout_seconds=settings.solver_timeout_seconds,
            random_seed=settings.solver_random_seed,
        )
        self.state_builder = ProductionStateBuilder(settings.daily_capacity_hours)
        self.advisory_capacity_service = (
            advisory_capacity_service or AdvisoryCapacityService()
        )

    def analyze(
        self,
        frame: pd.DataFrame,
        request: AnalyzeOrderRequest,
        *,
        input_data_version: str,
    ) -> AnalyzeOrderResponse:
        analysis_started = perf_counter()
        request_id = uuid4().hex
        ai_advisory = AdvisoryEvidence.unavailable(
            SupportResult(
                SupportStatus.UNKNOWN_ENVIRONMENT,
                "AI capacity intelligence unavailable for this production environment.",
            )
        )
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
                request_id=request_id,
                input_data_version=input_data_version,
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
                ai_advisory=ai_advisory,
                analysis_started=analysis_started,
            )

        try:
            state = self.state_builder.build(frame, planning_date=planning_date)
        except ProductionStateError as exc:
            return self._response(
                request_id=request_id,
                input_data_version=input_data_version,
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
                ai_advisory=ai_advisory,
                analysis_started=analysis_started,
            )

        ai_advisory = self.advisory_capacity_service.evaluate(state, request)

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
                request_id=request_id,
                input_data_version=input_data_version,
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
                ai_advisory=ai_advisory,
                analysis_started=analysis_started,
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
        assigned = (
            scheduled_incoming.assigned_workcenter
            if scheduled_incoming
            else request.workcenter
        )
        duration = (
            scheduled_incoming.processing_hours
            if scheduled_incoming
            else duration_by_resource[assigned]
        )
        review_cause = (
            "the confidence guardrail requires review"
            if low_confidence
            else (
                selected_prediction.authorization_reason
                if selected_prediction is not None
                else "duration evidence is unavailable"
            )
        )
        exact_resolution = resolve_requested_scenario(
            feasible=result.feasible,
            automatic_commitment_allowed=not prediction_requires_review,
            safe_reason=(
                f"The {duration}-hour conservative job fits on workcenter {assigned} by "
                f"{scheduled_incoming.completion_time if scheduled_incoming else 'the requested date'}, "
                "with every existing due date protected."
            ),
            review_reason=(
                "The conservative schedule is capacity-feasible, but the selected ML "
                f"duration {review_cause} and requires manual review before any commitment."
            ),
            affected_orders=list(result.affected_job_ids),
        )
        if exact_resolution is not None:
            return self._response(
                request_id=request_id,
                input_data_version=input_data_version,
                request=request,
                planning_date=planning_date,
                result=result,
                baseline_runtime_ms=baseline.runtime_ms,
                duration_by_resource=duration_by_resource,
                duration_source=duration_source,
                predictions=predictions,
                reason=exact_resolution.reason,
                affected_orders=exact_resolution.affected_orders,
                existing_commitments_safe=True,
                decision_status=DecisionStatus(exact_resolution.status),
                ai_advisory=ai_advisory,
                analysis_started=analysis_started,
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
            duration_resolver=lambda quantity, workcenters: self._durations_for(
                request=request,
                quantity=quantity,
                resources=workcenters,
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
        alternative_resolution = resolve_alternative_scenarios(
            requested_reason=requested_reason,
            evaluated_count=len(generation.evaluated),
            recommended=recommended,
        )
        affected_orders = (
            alternative_resolution.affected_orders
            if recommended is not None
            else requested_affected_orders
        )
        return self._response(
            request_id=request_id,
            input_data_version=input_data_version,
            request=request,
            planning_date=planning_date,
            result=result,
            baseline_runtime_ms=baseline.runtime_ms,
            duration_by_resource=duration_by_resource,
            duration_source=duration_source,
            predictions=predictions,
            reason=alternative_resolution.reason,
            affected_orders=affected_orders,
            requested_affected_orders=requested_affected_orders,
            requested_reason=requested_reason,
            existing_commitments_safe=result.schedule_found,
            decision_status=DecisionStatus(alternative_resolution.status),
            recommended_scenario=recommended,
            evaluated_scenarios=generation.evaluated,
            skipped_scenarios=generation.skipped,
            scenario_generation_runtime_ms=generation.runtime_ms,
            ai_advisory=ai_advisory,
            analysis_started=analysis_started,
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
        )

    def _durations_for(
        self,
        *,
        request: AnalyzeOrderRequest,
        quantity: float,
        resources: tuple[str, ...],
    ) -> tuple[dict[str, int], list[DurationPrediction], str]:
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
                    quantity=quantity,
                    data_classification=data_classification,
                    model_version=prediction.model_version,
                    predicted_processing_time=prediction.predicted_processing_time,
                    lower_bound=prediction.lower_bound,
                    upper_bound=prediction.upper_bound,
                    nominal_coverage=prediction.nominal_coverage,
                    confidence_label=prediction.confidence_label,
                    schedule_duration_hours=schedule_duration,
                    low_confidence_fallback_required=(
                        prediction.low_confidence_fallback.required
                    ),
                    artifact_commitment_allowed=(
                        prediction.artifact_commitment_allowed
                    ),
                    automatic_commitment_allowed=(
                        prediction.artifact_commitment_allowed
                        and prediction.confidence_label != "LOW"
                    ),
                    authorization_reason=prediction.authorization_reason,
                    warnings=prediction.warnings,
                )
            )
        return durations, predictions, "ML_INTERVAL_UPPER_BOUND"

    def _response(
        self,
        *,
        request_id: str,
        input_data_version: str,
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
        ai_advisory: AdvisoryEvidence,
        analysis_started: float,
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
        safe = is_safe_decision(resolved_status.value)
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
        evaluated = evaluated_scenarios or []
        requested_trace = ScenarioTraceResult(
            scenario_id="requested",
            scenario_type="REQUESTED",
            feasible=technically_feasible,
            solver_status=result.solver_status,
            runtime_ms=result.runtime_ms,
        )
        alternative_traces = [
            ScenarioTraceResult(
                scenario_id=scenario.scenario_id,
                scenario_type=scenario.scenario_type.value,
                feasible=scenario.feasible,
                solver_status=scenario.solver_status,
                runtime_ms=scenario.runtime_ms,
                rank=scenario.rank,
                duration_predictions=scenario.duration_predictions,
            )
            for scenario in evaluated
        ]
        trace_predictions = [
            *predictions,
            *(
                prediction
                for scenario in evaluated
                for prediction in scenario.duration_predictions
            ),
        ]
        solver_observed_makespan = (
            float(max(job.completion_slot for job in result.schedule))
            if result.schedule
            else None
        )
        ai_advisory = attach_solver_observation(
            ai_advisory,
            solver_observed_makespan=solver_observed_makespan,
            solver_unit="production_hour_slot" if solver_observed_makespan is not None else None,
        )
        if ai_advisory.agreement_class in {
            AgreementClass.AI_UNDER_ESTIMATES,
            AgreementClass.AI_OVER_ESTIMATES,
        }:
            logger.warning(
                "Advisory AI disagrees with the authoritative solver observation",
                extra={
                    "event": "ai_solver_disagreement",
                    "agreement_class": ai_advisory.agreement_class.value,
                    "environment_id": ai_advisory.environment_id,
                },
            )
        elif (
            ai_advisory.agreement_class
            is AgreementClass.AI_BOUND_CONTAINS_SOLVER_RESULT
        ):
            logger.info(
                "Advisory AI upper bound contains the authoritative solver observation",
                extra={
                    "event": "ai_solver_supporting_evidence",
                    "agreement_class": ai_advisory.agreement_class.value,
                    "environment_id": ai_advisory.environment_id,
                },
            )
        ai_transport = _ai_advisory_result(ai_advisory)
        full_decision_runtime_ms = (perf_counter() - analysis_started) * 1000
        return AnalyzeOrderResponse(
            status=resolved_status,
            feasibility="SAFE" if safe else "NOT_SAFE",
            summary=DecisionSummary(
                headline=status_headline(resolved_status.value),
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
            evaluated_scenarios=evaluated,
            skipped_scenarios=skipped_scenarios or [],
            ranking_policy=RANKING_POLICY if evaluated else [],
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
                evaluated_scenarios=len(evaluated),
                objective_value=result.objective_value,
                best_objective_bound=result.best_objective_bound,
                daily_capacity_hours=self.settings.daily_capacity_hours,
                overtime_hours_per_day=request.overtime_hours_per_day,
                planning_date=planning_date,
                ai_advisory=ai_transport,
                full_decision_runtime_ms=full_decision_runtime_ms,
            ),
            decision_trace=DecisionTrace(
                request_id=request_id,
                input_data_version=input_data_version,
                model_versions=sorted(
                    {prediction.model_version for prediction in trace_predictions}
                ),
                predictions=trace_predictions,
                confidence_result=(
                    recommended_scenario.confidence_label
                    if recommended_scenario is not None
                    else _worst_prediction_confidence(predictions)
                )
                or "UNAVAILABLE",
                conservative_duration_policy="CEIL_INTERVAL_UPPER_BOUND_HOURS",
                requested_scenario=requested_trace,
                generated_scenarios=[scenario.scenario_id for scenario in evaluated],
                solver_results=[requested_trace, *alternative_traces],
                ranking_result=[
                    scenario.scenario_id
                    for scenario in sorted(
                        (item for item in evaluated if item.rank is not None),
                        key=lambda item: item.rank or 0,
                    )
                ],
                final_decision=resolved_status,
                ai_advisory=ai_transport,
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


def _ai_advisory_result(evidence: AdvisoryEvidence) -> AIAdvisoryResult:
    """Map advisory evidence into technical metadata without business semantics."""

    return AIAdvisoryResult(
        available=evidence.available,
        execution_mode="AI_ADVISORY",
        support_status=evidence.support_status.value,
        message=evidence.message,
        environment_id=evidence.environment_id,
        predicted_plan_makespan=evidence.point_estimate,
        upper_plan_makespan_bound=evidence.upper_bound,
        target_name=evidence.target_name,
        target_unit=evidence.target_unit,
        model_version=evidence.model_version,
        authorization_status=evidence.authorization_status,
        warnings=list(evidence.warnings),
        latency_ms=evidence.latency_ms,
        artifact_hashes_verified=evidence.artifact_hashes_verified,
        solver_observed_makespan=evidence.solver_observed_makespan,
        solver_observed_makespan_unit=evidence.solver_observed_makespan_unit,
        ai_absolute_error=evidence.ai_absolute_error,
        ai_upper_bound_contains_solver_result=(
            evidence.ai_upper_bound_contains_solver_result
        ),
        agreement_class=evidence.agreement_class.value,
    )


def _worst_prediction_confidence(predictions: list[DurationPrediction]) -> str:
    """Return the most conservative confidence represented in a decision."""

    if not predictions:
        return "UNAVAILABLE"
    confidence_order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    return min(
        (prediction.confidence_label for prediction in predictions),
        key=lambda label: confidence_order.get(label, -1),
    )
