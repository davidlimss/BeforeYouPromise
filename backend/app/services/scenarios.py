"""Deterministic Phase 5 alternative promise scenario generation and ranking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable

from backend.app.config.settings import Settings
from backend.app.schemas.orders import (
    AlternativeScenario,
    AnalyzeOrderRequest,
    DurationPrediction,
    ScenarioType,
)
from optimizer.capacity import ProductionJob, production_hours_through
from optimizer.production_optimizer import (
    OptimizedJob,
    ProductionFeasibilityOptimizer,
    ProductionOptimizationResult,
)

RANKING_POLICY = [
    "Protect every existing commitment; discard candidates without a protected schedule.",
    "Maximize the fraction of requested quantity completed by the original due date.",
    "Minimize customer-relative tardiness for full completion.",
    "Minimize scheduled overtime hours.",
    "Minimize configured incremental cost.",
    "Break exact ties by deterministic scenario type and scenario ID.",
]

_SCENARIO_TYPE_ORDER = {
    ScenarioType.RESOURCE_REASSIGNMENT: 0,
    ScenarioType.OVERTIME: 1,
    ScenarioType.PARTIAL_DELIVERY: 2,
    ScenarioType.LATER_DEADLINE: 3,
}

DurationResolver = Callable[
    [float, tuple[str, ...], float | None],
    tuple[dict[str, int], list[DurationPrediction], str],
]


@dataclass(frozen=True)
class ScenarioGenerationResult:
    evaluated: list[AlternativeScenario]
    recommended: AlternativeScenario | None
    skipped: list[str]
    runtime_ms: int


class AlternativeScenarioGenerator:
    """Evaluate one-lever alternatives and rank feasible results transparently."""

    def __init__(
        self,
        *,
        optimizer: ProductionFeasibilityOptimizer,
        settings: Settings,
        duration_resolver: DurationResolver,
    ) -> None:
        self.optimizer = optimizer
        self.settings = settings
        self.duration_resolver = duration_resolver

    def generate(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        request: AnalyzeOrderRequest,
        planning_date: date,
        baseline: ProductionOptimizationResult,
        duration_by_resource: dict[str, int],
        predictions: list[DurationPrediction],
        supported_workcenters: frozenset[str],
    ) -> ScenarioGenerationResult:
        candidates: list[AlternativeScenario] = []
        skipped: list[str] = []
        runtime_ms = 0

        later, runtime = self._later_deadline(
            active_jobs=active_jobs,
            request=request,
            planning_date=planning_date,
            baseline=baseline,
            duration_by_resource=duration_by_resource,
            predictions=predictions,
        )
        runtime_ms += runtime
        candidates.append(later)

        overtime, runtime, overtime_skipped = self._overtime(
            active_jobs=active_jobs,
            request=request,
            planning_date=planning_date,
            duration_by_resource=duration_by_resource,
            predictions=predictions,
        )
        runtime_ms += runtime
        if overtime is not None:
            candidates.append(overtime)
        if overtime_skipped:
            skipped.append(overtime_skipped)

        partial, runtime = self._partial_delivery(
            active_jobs=active_jobs,
            request=request,
            planning_date=planning_date,
            baseline=baseline,
        )
        runtime_ms += runtime
        candidates.extend(partial)

        supported_alternatives = tuple(
            workcenter
            for workcenter in request.eligible_workcenters
            if workcenter in supported_workcenters
        )
        unsupported_alternatives = tuple(
            workcenter
            for workcenter in request.eligible_workcenters
            if workcenter not in supported_workcenters
        )
        if unsupported_alternatives:
            skipped.append(
                "RESOURCE_REASSIGNMENT was not evaluated for "
                f"{', '.join(unsupported_alternatives)} because those workcenters do not "
                "appear in the uploaded production data."
            )
        if supported_alternatives:
            reassignment, runtime = self._resource_reassignment(
                active_jobs=active_jobs,
                request=request,
                planning_date=planning_date,
                baseline=baseline,
                duration_by_resource=duration_by_resource,
                predictions=predictions,
                workcenters=supported_alternatives,
            )
            runtime_ms += runtime
            candidates.extend(reassignment)
        elif not request.eligible_workcenters:
            skipped.append(
                "RESOURCE_REASSIGNMENT was not evaluated because no eligible_workcenters "
                "were supplied in the request data."
            )

        ranked = _rank_candidates(candidates)
        recommended = next((candidate for candidate in ranked if candidate.rank == 1), None)
        return ScenarioGenerationResult(
            evaluated=ranked,
            recommended=recommended,
            skipped=skipped,
            runtime_ms=runtime_ms,
        )

    def _later_deadline(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        request: AnalyzeOrderRequest,
        planning_date: date,
        baseline: ProductionOptimizationResult,
        duration_by_resource: dict[str, int],
        predictions: list[DurationPrediction],
    ) -> tuple[AlternativeScenario, int]:
        total_runtime = 0
        last_result: ProductionOptimizationResult | None = None
        last_due_date = request.requested_due_date
        for days_later in range(1, request.scenario_policy.max_deadline_extension_days + 1):
            due_date = request.requested_due_date + timedelta(days=days_later)
            incoming = _incoming_job(
                request=request,
                planning_date=planning_date,
                quantity=request.quantity,
                due_date=due_date,
                workcenter=request.workcenter,
                processing_hours=duration_by_resource[request.workcenter],
                order_id=request.order_id,
            )
            result = self._solve(
                active_jobs=active_jobs,
                incoming=incoming,
                request=request,
                planning_date=planning_date,
                baseline=baseline,
                overtime_hours_per_day=request.overtime_hours_per_day,
            )
            total_runtime += result.runtime_ms
            last_result = result
            last_due_date = due_date
            if result.feasible:
                scheduled = _scheduled_incoming(result)
                customer_tardiness = self._customer_tardiness(
                    scheduled,
                    request=request,
                    planning_date=planning_date,
                    overtime_hours_per_day=request.overtime_hours_per_day,
                )
                return (
                    _scenario(
                        scenario_id=f"later-deadline-{due_date.isoformat()}",
                        scenario_type=ScenarioType.LATER_DEADLINE,
                        result=result,
                        reason=(
                            f"Move the full-order deadline from {request.requested_due_date.isoformat()} "
                            f"to {due_date.isoformat()}; all existing commitments remain protected "
                            f"and completion is {scheduled.completion_time}."
                        ),
                        changes=[f"deadline +{days_later} calendar day(s)"],
                        due_date=due_date,
                        total_quantity=request.quantity,
                        on_time_quantity=(
                            request.quantity if customer_tardiness == 0 else 0
                        ),
                        completion_time=scheduled.completion_time,
                        customer_tardiness_hours=customer_tardiness,
                        extra_cost=0,
                        predictions=_predictions_for(request.workcenter, predictions),
                    ),
                    total_runtime,
                )

        assert last_result is not None
        return (
            _scenario(
                scenario_id="later-deadline-not-found",
                scenario_type=ScenarioType.LATER_DEADLINE,
                result=last_result,
                reason=(
                    "No protected full-delivery deadline was found through "
                    f"{last_due_date.isoformat()} within the configured "
                    f"{request.scenario_policy.max_deadline_extension_days}-day search window."
                ),
                changes=[
                    f"searched deadline extensions through +{request.scenario_policy.max_deadline_extension_days} days"
                ],
                due_date=last_due_date,
                total_quantity=request.quantity,
                on_time_quantity=0,
                completion_time=_optional_completion(last_result),
                customer_tardiness_hours=last_result.tardiness_hours,
                extra_cost=0,
                predictions=_predictions_for(request.workcenter, predictions),
                feasible_override=False,
            ),
            total_runtime,
        )

    def _overtime(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        request: AnalyzeOrderRequest,
        planning_date: date,
        duration_by_resource: dict[str, int],
        predictions: list[DurationPrediction],
    ) -> tuple[AlternativeScenario | None, int, str | None]:
        maximum = request.scenario_policy.max_overtime_hours_per_day
        if maximum <= request.overtime_hours_per_day:
            return (
                None,
                0,
                "OVERTIME was not evaluated because the configured alternative overtime cap "
                "does not exceed the requested scenario's overtime level.",
            )

        total_runtime = 0
        last_result: ProductionOptimizationResult | None = None
        last_level = request.overtime_hours_per_day
        for overtime_level in range(request.overtime_hours_per_day + 1, maximum + 1):
            alternative_baseline = self.optimizer.solve(
                active_jobs,
                planning_date=planning_date,
                daily_capacity_hours=self.settings.daily_capacity_hours,
                overtime_hours_per_day=overtime_level,
                setup_time_hours=request.setup_time_hours,
                allow_incoming_tardiness=False,
                workday_start_hour=self.settings.workday_start_hour,
            )
            total_runtime += alternative_baseline.runtime_ms
            last_level = overtime_level
            if not alternative_baseline.feasible:
                last_result = alternative_baseline
                continue
            incoming = _incoming_job(
                request=request,
                planning_date=planning_date,
                quantity=request.quantity,
                due_date=request.requested_due_date,
                workcenter=request.workcenter,
                processing_hours=duration_by_resource[request.workcenter],
                order_id=request.order_id,
            )
            result = self._solve(
                active_jobs=active_jobs,
                incoming=incoming,
                request=request,
                planning_date=planning_date,
                baseline=alternative_baseline,
                overtime_hours_per_day=overtime_level,
            )
            total_runtime += result.runtime_ms
            last_result = result
            if result.feasible:
                scheduled = _scheduled_incoming(result)
                extra_cost = (
                    result.overtime_hours
                    * request.scenario_policy.overtime_cost_per_hour
                )
                return (
                    _scenario(
                        scenario_id=f"overtime-{overtime_level}h-per-day",
                        scenario_type=ScenarioType.OVERTIME,
                        result=result,
                        reason=(
                            f"Enable up to {overtime_level} overtime hour(s) per weekday; "
                            f"the full order completes by {scheduled.completion_time} with "
                            f"{result.overtime_hours} scheduled overtime hour(s)."
                        ),
                        changes=[f"overtime capacity {overtime_level} hour(s) per weekday"],
                        due_date=request.requested_due_date,
                        total_quantity=request.quantity,
                        on_time_quantity=request.quantity,
                        completion_time=scheduled.completion_time,
                        customer_tardiness_hours=0,
                        extra_cost=extra_cost,
                        predictions=_predictions_for(request.workcenter, predictions),
                    ),
                    total_runtime,
                    None,
                )

        assert last_result is not None
        return (
            _scenario(
                scenario_id="overtime-not-feasible",
                scenario_type=ScenarioType.OVERTIME,
                result=last_result,
                reason=(
                    f"Up to {last_level} overtime hour(s) per weekday did not produce an "
                    "on-time protected schedule."
                ),
                changes=[f"tested overtime through {last_level} hour(s) per weekday"],
                due_date=request.requested_due_date,
                total_quantity=request.quantity,
                on_time_quantity=0,
                completion_time=_optional_completion(last_result),
                customer_tardiness_hours=last_result.tardiness_hours,
                extra_cost=(
                    last_result.overtime_hours
                    * request.scenario_policy.overtime_cost_per_hour
                ),
                predictions=_predictions_for(request.workcenter, predictions),
                feasible_override=False,
            ),
            total_runtime,
            None,
        )

    def _partial_delivery(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        request: AnalyzeOrderRequest,
        planning_date: date,
        baseline: ProductionOptimizationResult,
    ) -> tuple[list[AlternativeScenario], int]:
        candidates: list[AlternativeScenario] = []
        total_runtime = 0
        for fraction in request.scenario_policy.partial_delivery_fractions:
            partial_quantity = round(request.quantity * fraction, 6)
            remaining_quantity = round(request.quantity - partial_quantity, 6)
            supplied_partial = (
                request.processing_time * fraction
                if request.processing_time is not None
                else None
            )
            supplied_remainder = (
                request.processing_time * (1 - fraction)
                if request.processing_time is not None
                else None
            )
            partial_durations, partial_predictions, _source = self.duration_resolver(
                partial_quantity,
                (request.workcenter,),
                supplied_partial,
            )
            remainder_durations, remainder_predictions, _source = self.duration_resolver(
                remaining_quantity,
                (request.workcenter,),
                supplied_remainder,
            )
            partial_job = _incoming_job(
                request=request,
                planning_date=planning_date,
                quantity=partial_quantity,
                due_date=request.requested_due_date,
                workcenter=request.workcenter,
                processing_hours=partial_durations[request.workcenter],
                order_id=f"{request.order_id}-PARTIAL",
            )
            partial_result = self._solve(
                active_jobs=active_jobs,
                incoming=partial_job,
                request=request,
                planning_date=planning_date,
                baseline=baseline,
                overtime_hours_per_day=request.overtime_hours_per_day,
            )
            total_runtime += partial_result.runtime_ms
            all_predictions = [*partial_predictions, *remainder_predictions]
            scenario_id = f"partial-delivery-{fraction:g}"
            if not partial_result.feasible:
                candidates.append(
                    _scenario(
                        scenario_id=scenario_id,
                        scenario_type=ScenarioType.PARTIAL_DELIVERY,
                        result=partial_result,
                        reason=(
                            f"Delivering {partial_quantity:g} of {request.quantity:g} units by "
                            "the requested date is not feasible while existing commitments remain protected."
                        ),
                        changes=[f"first delivery {fraction:.0%} of requested quantity"],
                        due_date=request.requested_due_date,
                        total_quantity=request.quantity,
                        on_time_quantity=0,
                        completion_time=_optional_completion(partial_result),
                        customer_tardiness_hours=partial_result.tardiness_hours,
                        extra_cost=request.scenario_policy.partial_delivery_fixed_cost,
                        predictions=all_predictions,
                        feasible_override=False,
                        first_delivery_quantity=partial_quantity,
                        remaining_quantity=remaining_quantity,
                    )
                )
                continue

            partial_commitment = ProductionJob(
                order_id=partial_job.order_id,
                product_family=partial_job.product_family,
                quantity=partial_job.quantity,
                due_date=partial_job.due_date,
                workcenter=partial_job.workcenter,
                processing_hours=partial_job.processing_hours,
                release_date=partial_job.release_date,
                priority=partial_job.priority,
                is_incoming=False,
                setup_family=partial_job.setup_family,
            )
            remainder_job = _incoming_job(
                request=request,
                planning_date=planning_date,
                quantity=remaining_quantity,
                due_date=request.requested_due_date,
                workcenter=request.workcenter,
                processing_hours=remainder_durations[request.workcenter],
                order_id=f"{request.order_id}-REMAINDER",
            )
            combined = self._solve(
                active_jobs=(*active_jobs, partial_commitment),
                incoming=remainder_job,
                request=request,
                planning_date=planning_date,
                baseline=baseline,
                overtime_hours_per_day=request.overtime_hours_per_day,
            )
            total_runtime += combined.runtime_ms
            partial_scheduled = next(
                (item for item in combined.schedule if item.order_id == partial_job.order_id),
                None,
            )
            remainder_scheduled = next(
                (item for item in combined.schedule if item.is_incoming),
                None,
            )
            feasible = partial_scheduled is not None and remainder_scheduled is not None
            on_time_quantity = partial_quantity
            if feasible and combined.tardiness_hours == 0:
                on_time_quantity = request.quantity
            reason = (
                f"Deliver {partial_quantity:g} of {request.quantity:g} units by "
                f"{partial_scheduled.completion_time if partial_scheduled else 'an unavailable time'}; "
                f"deliver the remaining {remaining_quantity:g} units by "
                f"{remainder_scheduled.completion_time if remainder_scheduled else 'an unavailable time'}."
                if feasible
                else "The split could not produce a complete protected schedule."
            )
            candidates.append(
                _scenario(
                    scenario_id=scenario_id,
                    scenario_type=ScenarioType.PARTIAL_DELIVERY,
                    result=combined,
                    reason=reason,
                    changes=[f"first delivery {fraction:.0%} of requested quantity"],
                    due_date=request.requested_due_date,
                    total_quantity=request.quantity,
                    on_time_quantity=on_time_quantity if feasible else 0,
                    completion_time=(
                        remainder_scheduled.completion_time
                        if remainder_scheduled is not None
                        else None
                    ),
                    customer_tardiness_hours=combined.tardiness_hours,
                    extra_cost=request.scenario_policy.partial_delivery_fixed_cost,
                    predictions=all_predictions,
                    feasible_override=feasible,
                    first_delivery_quantity=partial_quantity,
                    first_delivery_time=(
                        partial_scheduled.completion_time
                        if partial_scheduled is not None
                        else None
                    ),
                    remaining_quantity=remaining_quantity,
                    remaining_completion_time=(
                        remainder_scheduled.completion_time
                        if remainder_scheduled is not None
                        else None
                    ),
                )
            )
            if feasible:
                break
        return candidates, total_runtime

    def _resource_reassignment(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        request: AnalyzeOrderRequest,
        planning_date: date,
        baseline: ProductionOptimizationResult,
        duration_by_resource: dict[str, int],
        predictions: list[DurationPrediction],
        workcenters: tuple[str, ...],
    ) -> tuple[list[AlternativeScenario], int]:
        candidates = []
        total_runtime = 0
        for workcenter in workcenters:
            incoming = _incoming_job(
                request=request,
                planning_date=planning_date,
                quantity=request.quantity,
                due_date=request.requested_due_date,
                workcenter=workcenter,
                processing_hours=duration_by_resource[workcenter],
                order_id=request.order_id,
            )
            result = self._solve(
                active_jobs=active_jobs,
                incoming=incoming,
                request=request,
                planning_date=planning_date,
                baseline=baseline,
                overtime_hours_per_day=request.overtime_hours_per_day,
            )
            total_runtime += result.runtime_ms
            scheduled = next((item for item in result.schedule if item.is_incoming), None)
            reason = (
                f"Reassign the full order from {request.workcenter} to evidence-backed "
                f"workcenter {workcenter}; completion is {scheduled.completion_time}."
                if result.feasible and scheduled is not None
                else (
                    f"Workcenter {workcenter} was supplied as eligible, but it cannot meet the "
                    "requested date while protecting existing commitments."
                )
            )
            candidates.append(
                _scenario(
                    scenario_id=f"resource-reassignment-{workcenter}",
                    scenario_type=ScenarioType.RESOURCE_REASSIGNMENT,
                    result=result,
                    reason=reason,
                    changes=[f"workcenter {request.workcenter} -> {workcenter}"],
                    due_date=request.requested_due_date,
                    total_quantity=request.quantity,
                    on_time_quantity=request.quantity if result.feasible else 0,
                    completion_time=scheduled.completion_time if scheduled else None,
                    customer_tardiness_hours=result.tardiness_hours,
                    extra_cost=(
                        request.scenario_policy.resource_reassignment_cost_by_workcenter.get(
                            workcenter,
                            request.scenario_policy.resource_reassignment_fixed_cost,
                        )
                    ),
                    predictions=_predictions_for(workcenter, predictions),
                )
            )
        return candidates, total_runtime

    def _solve(
        self,
        *,
        active_jobs: tuple[ProductionJob, ...],
        incoming: ProductionJob,
        request: AnalyzeOrderRequest,
        planning_date: date,
        baseline: ProductionOptimizationResult,
        overtime_hours_per_day: int,
    ) -> ProductionOptimizationResult:
        return self.optimizer.solve(
            (*active_jobs, incoming),
            planning_date=planning_date,
            daily_capacity_hours=self.settings.daily_capacity_hours,
            overtime_hours_per_day=overtime_hours_per_day,
            setup_time_hours=request.setup_time_hours,
            allow_incoming_tardiness=True,
            baseline_schedule=baseline.schedule,
            workday_start_hour=self.settings.workday_start_hour,
        )

    def _customer_tardiness(
        self,
        scheduled: OptimizedJob,
        *,
        request: AnalyzeOrderRequest,
        planning_date: date,
        overtime_hours_per_day: int,
    ) -> int:
        original_due_slot = production_hours_through(
            planning_date,
            request.requested_due_date,
            self.settings.daily_capacity_hours + overtime_hours_per_day,
        )
        return max(0, scheduled.completion_slot - original_due_slot)


def _incoming_job(
    *,
    request: AnalyzeOrderRequest,
    planning_date: date,
    quantity: float,
    due_date: date,
    workcenter: str,
    processing_hours: int,
    order_id: str,
) -> ProductionJob:
    return ProductionJob(
        order_id=order_id,
        product_family=request.product_family,
        quantity=quantity,
        due_date=due_date,
        workcenter=workcenter,
        processing_hours=processing_hours,
        release_date=max(request.release_date or planning_date, planning_date),
        priority=request.priority,
        is_incoming=True,
        setup_family=request.setup_family or request.product_family,
    )


def _scenario(
    *,
    scenario_id: str,
    scenario_type: ScenarioType,
    result: ProductionOptimizationResult,
    reason: str,
    changes: list[str],
    due_date: date,
    total_quantity: float,
    on_time_quantity: float,
    completion_time: str | None,
    customer_tardiness_hours: int,
    extra_cost: float,
    predictions: list[DurationPrediction],
    feasible_override: bool | None = None,
    first_delivery_quantity: float | None = None,
    first_delivery_time: str | None = None,
    remaining_quantity: float | None = None,
    remaining_completion_time: str | None = None,
) -> AlternativeScenario:
    feasible = result.feasible if feasible_override is None else feasible_override
    automatic = all(prediction.automatic_commitment_allowed for prediction in predictions)
    return AlternativeScenario(
        scenario_id=scenario_id,
        scenario_type=scenario_type,
        feasible=feasible,
        automatic_commitment_allowed=automatic,
        existing_commitments_safe=result.schedule_found,
        reason=reason,
        changes=changes,
        due_date=due_date,
        assigned_workcenter=(
            next((item.assigned_workcenter for item in result.schedule if item.is_incoming), None)
        ),
        on_time_quantity=on_time_quantity,
        total_quantity=total_quantity,
        on_time_quantity_ratio=round(on_time_quantity / total_quantity, 6),
        completion_time=_as_datetime(completion_time),
        first_delivery_quantity=first_delivery_quantity,
        first_delivery_time=_as_datetime(first_delivery_time),
        remaining_quantity=remaining_quantity,
        remaining_completion_time=_as_datetime(remaining_completion_time),
        customer_tardiness_hours=customer_tardiness_hours,
        overtime_hours=result.overtime_hours,
        extra_cost=round(extra_cost, 2),
        affected_jobs=list(result.affected_job_ids),
        confidence_label=_worst_confidence(predictions),
        solver_status=result.solver_status,
        runtime_ms=result.runtime_ms,
    )


def _rank_candidates(candidates: list[AlternativeScenario]) -> list[AlternativeScenario]:
    feasible = sorted(
        (
            candidate
            for candidate in candidates
            if candidate.feasible and candidate.existing_commitments_safe
        ),
        key=lambda candidate: (
            -candidate.on_time_quantity_ratio,
            candidate.customer_tardiness_hours,
            candidate.overtime_hours,
            candidate.extra_cost,
            _SCENARIO_TYPE_ORDER[candidate.scenario_type],
            candidate.scenario_id,
        ),
    )
    ranked = [
        candidate.model_copy(update={"rank": index})
        for index, candidate in enumerate(feasible, start=1)
    ]
    infeasible = [
        candidate.model_copy(update={"rank": None})
        for candidate in candidates
        if not (candidate.feasible and candidate.existing_commitments_safe)
    ]
    return [*ranked, *infeasible]


def _scheduled_incoming(result: ProductionOptimizationResult) -> OptimizedJob:
    scheduled = next((item for item in result.schedule if item.is_incoming), None)
    if scheduled is None:
        raise ValueError("A feasible candidate did not contain its incoming order.")
    return scheduled


def _predictions_for(
    workcenter: str,
    predictions: list[DurationPrediction],
) -> list[DurationPrediction]:
    return [prediction for prediction in predictions if prediction.workcenter == workcenter]


def _worst_confidence(predictions: list[DurationPrediction]) -> str | None:
    if not predictions:
        return None
    order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    return min(
        (prediction.confidence_label for prediction in predictions),
        key=lambda label: order.get(label, -1),
    )


def _optional_completion(result: ProductionOptimizationResult) -> str | None:
    return next(
        (item.completion_time for item in result.schedule if item.is_incoming),
        None,
    )


def _as_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
