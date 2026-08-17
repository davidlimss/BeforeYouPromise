"""Phase 4 CP-SAT production feasibility with protected existing commitments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from time import perf_counter
from typing import Iterable

from ortools.sat.python import cp_model

from optimizer.capacity import (
    ProductionJob,
    production_hours_before,
    production_hours_through,
)

FORMULATION_VERSION = "cp-sat-production-feasibility-v2"


@dataclass(frozen=True)
class OptimizedJob:
    order_id: str
    assigned_workcenter: str
    start_slot: int
    completion_slot: int
    completion_time: str
    processing_hours: int
    setup_hours_before: int
    overtime_hours: int
    tardiness_hours: int
    is_incoming: bool


@dataclass(frozen=True)
class ProductionOptimizationResult:
    feasible: bool
    schedule_found: bool
    solver_status: str
    runtime_ms: int
    schedule: tuple[OptimizedJob, ...]
    affected_job_ids: tuple[str, ...]
    tardiness_hours: int
    overtime_hours: int
    objective_value: float | None
    best_objective_bound: float | None
    diagnostic: str | None = None


class ProductionFeasibilityOptimizer:
    """Optimize one finite production scenario with deterministic CP-SAT settings."""

    def __init__(self, *, timeout_seconds: float = 5.0, random_seed: int = 42) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        self.timeout_seconds = timeout_seconds
        self.random_seed = random_seed

    def solve(
        self,
        jobs: tuple[ProductionJob, ...] | list[ProductionJob],
        *,
        planning_date: date,
        daily_capacity_hours: int,
        overtime_hours_per_day: int = 0,
        setup_time_hours: int = 0,
        allow_incoming_tardiness: bool = True,
        baseline_schedule: tuple[OptimizedJob, ...] = (),
        workday_start_hour: int = 8,
    ) -> ProductionOptimizationResult:
        started = perf_counter()
        _validate_solve_inputs(
            daily_capacity_hours=daily_capacity_hours,
            overtime_hours_per_day=overtime_hours_per_day,
            setup_time_hours=setup_time_hours,
            workday_start_hour=workday_start_hour,
        )
        ordered_jobs = tuple(jobs)
        if not ordered_jobs:
            return ProductionOptimizationResult(
                feasible=True,
                schedule_found=True,
                solver_status="OPTIMAL",
                runtime_ms=0,
                schedule=(),
                affected_job_ids=(),
                tardiness_hours=0,
                overtime_hours=0,
                objective_value=0.0,
                best_objective_bound=0.0,
            )

        extended_daily_hours = daily_capacity_hours + overtime_hours_per_day
        precheck = _precheck_jobs(ordered_jobs)
        if precheck is not None:
            return _failure(started, "INVALID_INPUT", precheck)

        release_slots = [
            production_hours_before(
                planning_date, job.release_date, extended_daily_hours
            )
            for job in ordered_jobs
        ]
        due_slots = [
            production_hours_through(
                planning_date, job.due_date, extended_daily_hours
            )
            for job in ordered_jobs
        ]
        maximum_durations = [
            max(job.processing_hours_for(resource) for resource in job.resource_options())
            for job in ordered_jobs
        ]
        if any(due_slots[index] <= release_slots[index] for index, job in enumerate(ordered_jobs) if not job.is_incoming):
            return _failure(
                started,
                "PRECHECK_INFEASIBLE",
                "An existing commitment has no production capacity in its release-to-due window.",
            )
        base_horizon = max(due_slots)
        if allow_incoming_tardiness and any(job.is_incoming for job in ordered_jobs):
            extra = sum(maximum_durations) + setup_time_hours * max(0, len(ordered_jobs) - 1)
            horizon = max(base_horizon, max(release_slots)) + max(1, extra)
        else:
            horizon = base_horizon
        if horizon <= 0:
            return _failure(started, "PRECHECK_INFEASIBLE", "No production horizon is available.")

        model = cp_model.CpModel()
        starts: list[cp_model.IntVar] = []
        ends: list[cp_model.IntVar] = []
        durations: list[cp_model.IntVar] = []
        assignments: dict[tuple[int, str], cp_model.BoolVar] = {}
        intervals_by_resource: dict[str, list[cp_model.IntervalVar]] = {}
        processing_overtime: list[cp_model.IntVar] = []
        tardiness_vars: list[cp_model.IntVar] = []

        for index, job in enumerate(ordered_jobs):
            resource_options = job.resource_options()
            duration_options = tuple(
                sorted({job.processing_hours_for(resource) for resource in resource_options})
            )
            minimum_duration = min(duration_options)
            maximum_duration = max(duration_options)
            start = model.new_int_var(
                release_slots[index],
                horizon - minimum_duration,
                f"start_{index}_{_safe_name(job.order_id)}",
            )
            end = model.new_int_var(
                release_slots[index] + minimum_duration,
                horizon,
                f"end_{index}_{_safe_name(job.order_id)}",
            )
            duration = model.new_int_var(
                minimum_duration,
                maximum_duration,
                f"duration_{index}_{_safe_name(job.order_id)}",
            )
            model.add(end == start + duration)
            starts.append(start)
            ends.append(end)
            durations.append(duration)

            assignment_literals = []
            for resource in resource_options:
                presence = model.new_bool_var(
                    f"assign_{index}_{_safe_name(job.order_id)}_{_safe_name(resource)}"
                )
                assigned_duration = job.processing_hours_for(resource)
                interval = model.new_optional_interval_var(
                    start,
                    assigned_duration,
                    end,
                    presence,
                    f"interval_{index}_{_safe_name(job.order_id)}_{_safe_name(resource)}",
                )
                model.add(duration == assigned_duration).only_enforce_if(presence)
                assignments[index, resource] = presence
                intervals_by_resource.setdefault(resource, []).append(interval)
                assignment_literals.append(presence)
            model.add_exactly_one(assignment_literals)

            if not job.is_incoming or not allow_incoming_tardiness:
                model.add(end <= due_slots[index])
            if job.is_incoming:
                tardiness = model.new_int_var(0, horizon, f"tardiness_{index}")
                model.add_max_equality(tardiness, [end - due_slots[index], 0])
                tardiness_vars.append(tardiness)

            overtime = model.new_int_var(0, maximum_duration, f"processing_overtime_{index}")
            overtime_tuples = []
            for possible_duration in duration_options:
                for possible_start in range(
                    release_slots[index], horizon - possible_duration + 1
                ):
                    overtime_tuples.append(
                        (
                            possible_start,
                            possible_duration,
                            _overtime_hours_between(
                                possible_start,
                                possible_start + possible_duration,
                                daily_capacity_hours,
                                extended_daily_hours,
                            ),
                        )
                    )
            model.add_allowed_assignments(
                [start, duration, overtime], overtime_tuples
            )
            processing_overtime.append(overtime)

        for intervals in intervals_by_resource.values():
            model.add_no_overlap(intervals)

        setup_arcs: list[tuple[cp_model.BoolVar, int, int, cp_model.IntVar | None]] = []
        for resource in sorted(intervals_by_resource):
            eligible_indices = [
                index
                for index, job in enumerate(ordered_jobs)
                if resource in job.resource_options()
            ]
            arcs: list[tuple[int, int, cp_model.LiteralT]] = []
            empty = model.new_bool_var(f"resource_empty_{_safe_name(resource)}")
            arcs.append((0, 0, empty))
            node_for_index = {
                job_index: node_index
                for node_index, job_index in enumerate(eligible_indices, start=1)
            }
            for job_index, node in node_for_index.items():
                presence = assignments[job_index, resource]
                arcs.append((node, node, presence.Not()))
                arcs.append(
                    (
                        0,
                        node,
                        model.new_bool_var(f"first_{_safe_name(resource)}_{job_index}"),
                    )
                )
                arcs.append(
                    (
                        node,
                        0,
                        model.new_bool_var(f"last_{_safe_name(resource)}_{job_index}"),
                    )
                )
            for predecessor_index, predecessor_node in node_for_index.items():
                for successor_index, successor_node in node_for_index.items():
                    if predecessor_index == successor_index:
                        continue
                    arc = model.new_bool_var(
                        f"sequence_{_safe_name(resource)}_{predecessor_index}_{successor_index}"
                    )
                    arcs.append((predecessor_node, successor_node, arc))
                    transition = _transition_hours(
                        ordered_jobs[predecessor_index],
                        ordered_jobs[successor_index],
                        setup_time_hours,
                    )
                    model.add(
                        starts[successor_index]
                        >= ends[predecessor_index] + transition
                    ).only_enforce_if(arc)
                    setup_overtime = None
                    if transition:
                        setup_overtime = model.new_int_var(
                            0,
                            transition,
                            f"setup_overtime_{_safe_name(resource)}_{predecessor_index}_{successor_index}",
                        )
                        setup_overtime_tuples = []
                        for possible_start in range(
                            release_slots[successor_index],
                            horizon - min(
                                ordered_jobs[successor_index].processing_hours_for(option)
                                for option in ordered_jobs[successor_index].resource_options()
                            )
                            + 1,
                        ):
                            setup_overtime_tuples.append((possible_start, 0, 0))
                            setup_overtime_tuples.append(
                                (
                                    possible_start,
                                    1,
                                    _overtime_hours_between(
                                        max(0, possible_start - transition),
                                        possible_start,
                                        daily_capacity_hours,
                                        extended_daily_hours,
                                    ),
                                )
                            )
                        model.add_allowed_assignments(
                            [starts[successor_index], arc, setup_overtime],
                            setup_overtime_tuples,
                        )
                    setup_arcs.append((arc, successor_index, transition, setup_overtime))
            model.add_circuit(arcs)

        overtime_terms: list[cp_model.IntVar] = list(processing_overtime)
        overtime_terms.extend(
            overtime
            for _arc, _successor, _transition, overtime in setup_arcs
            if overtime is not None
        )
        maximum_overtime = max(0, len(overtime_terms) * horizon)
        total_overtime = model.new_int_var(0, maximum_overtime, "total_overtime")
        model.add(total_overtime == sum(overtime_terms))
        total_tardiness = model.new_int_var(0, horizon, "total_tardiness")
        model.add(total_tardiness == sum(tardiness_vars))

        completion_expression = sum(
            (1 if job.is_incoming else 1_000 * job.priority) * ends[index]
            for index, job in enumerate(ordered_jobs)
        )
        completion_upper_bound = sum(
            (1 if job.is_incoming else 1_000 * job.priority) * horizon
            for job in ordered_jobs
        )
        overtime_weight = completion_upper_bound + 1
        tardiness_weight = (maximum_overtime + 1) * overtime_weight + completion_upper_bound + 1
        model.minimize(
            total_tardiness * tardiness_weight
            + total_overtime * overtime_weight
            + completion_expression
        )

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.timeout_seconds
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = self.random_seed
        status = solver.solve(model)
        runtime_ms = round((perf_counter() - started) * 1000)
        status_name = solver.status_name(status)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            diagnostic = (
                "Existing due dates, resource capacity, releases, and setup transitions cannot all be satisfied."
                if status == cp_model.INFEASIBLE
                else "No feasible incumbent was found within the solver time limit."
            )
            return ProductionOptimizationResult(
                feasible=False,
                schedule_found=False,
                solver_status=status_name,
                runtime_ms=runtime_ms,
                schedule=(),
                affected_job_ids=(),
                tardiness_hours=0,
                overtime_hours=0,
                objective_value=None,
                best_objective_bound=None,
                diagnostic=diagnostic,
            )

        setup_by_successor: dict[int, tuple[int, int]] = {}
        for arc, successor_index, transition, setup_overtime in setup_arcs:
            if solver.boolean_value(arc) and transition:
                setup_by_successor[successor_index] = (
                    transition,
                    solver.value(setup_overtime) if setup_overtime is not None else 0,
                )
        schedule_items = []
        for index, job in enumerate(ordered_jobs):
            assigned_resource = next(
                resource
                for resource in job.resource_options()
                if solver.boolean_value(assignments[index, resource])
            )
            setup_hours, setup_overtime_hours = setup_by_successor.get(index, (0, 0))
            tardiness_hours = max(0, solver.value(ends[index]) - due_slots[index])
            schedule_items.append(
                OptimizedJob(
                    order_id=job.order_id,
                    assigned_workcenter=assigned_resource,
                    start_slot=solver.value(starts[index]),
                    completion_slot=solver.value(ends[index]),
                    completion_time=_completion_time_for_slot(
                        planning_date,
                        solver.value(ends[index]),
                        extended_daily_hours,
                        workday_start_hour,
                    ).isoformat(),
                    processing_hours=solver.value(durations[index]),
                    setup_hours_before=setup_hours,
                    overtime_hours=solver.value(processing_overtime[index])
                    + setup_overtime_hours,
                    tardiness_hours=tardiness_hours,
                    is_incoming=job.is_incoming,
                )
            )
        schedule = tuple(
            sorted(
                schedule_items,
                key=lambda item: (
                    item.start_slot,
                    item.assigned_workcenter,
                    item.order_id,
                    item.is_incoming,
                ),
            )
        )
        tardiness_hours = solver.value(total_tardiness)
        feasible = tardiness_hours == 0
        affected = _affected_jobs(baseline_schedule, schedule)
        diagnostic = None
        if not feasible:
            diagnostic = (
                f"Existing commitments remain protected, but the incoming order completes "
                f"{tardiness_hours} production hours after its requested due-date capacity window."
            )
        return ProductionOptimizationResult(
            feasible=feasible,
            schedule_found=True,
            solver_status=status_name,
            runtime_ms=runtime_ms,
            schedule=schedule,
            affected_job_ids=affected,
            tardiness_hours=tardiness_hours,
            overtime_hours=solver.value(total_overtime),
            objective_value=solver.objective_value,
            best_objective_bound=solver.best_objective_bound,
            diagnostic=diagnostic,
        )


def _precheck_jobs(jobs: tuple[ProductionJob, ...]) -> str | None:
    if sum(job.is_incoming for job in jobs) > 1:
        return "The Phase 4 optimizer accepts exactly one incoming order per scenario."
    for job in jobs:
        resources = job.resource_options()
        if not resources:
            return f"Order {job.order_id!r} has no eligible workcenter."
        if len(set(resources)) != len(resources):
            return f"Order {job.order_id!r} contains duplicate eligible workcenters."
        for resource in resources:
            if not resource.strip():
                return f"Order {job.order_id!r} contains an empty eligible workcenter."
            if job.processing_hours_for(resource) <= 0:
                return f"Order {job.order_id!r} has a non-positive processing duration."
    return None


def _validate_solve_inputs(
    *,
    daily_capacity_hours: int,
    overtime_hours_per_day: int,
    setup_time_hours: int,
    workday_start_hour: int,
) -> None:
    if daily_capacity_hours <= 0:
        raise ValueError("daily_capacity_hours must be positive.")
    if overtime_hours_per_day < 0:
        raise ValueError("overtime_hours_per_day cannot be negative.")
    if setup_time_hours < 0:
        raise ValueError("setup_time_hours cannot be negative.")
    if not 0 <= workday_start_hour <= 23:
        raise ValueError("workday_start_hour must be between zero and 23.")
    if workday_start_hour + daily_capacity_hours + overtime_hours_per_day > 24:
        raise ValueError("Regular and overtime capacity cannot extend beyond midnight.")


def _transition_hours(
    predecessor: ProductionJob,
    successor: ProductionJob,
    setup_time_hours: int,
) -> int:
    if setup_time_hours == 0:
        return 0
    if not predecessor.setup_family or not successor.setup_family:
        return 0
    return setup_time_hours if predecessor.setup_family != successor.setup_family else 0


def _overtime_hours_between(
    start_slot: int,
    end_slot: int,
    regular_daily_hours: int,
    extended_daily_hours: int,
) -> int:
    if extended_daily_hours == regular_daily_hours:
        return 0
    return sum(
        1
        for slot in range(start_slot, end_slot)
        if slot % extended_daily_hours >= regular_daily_hours
    )


def _completion_time_for_slot(
    planning_date: date,
    completion_slot: int,
    daily_hours: int,
    workday_start_hour: int,
) -> datetime:
    if completion_slot <= 0:
        return datetime.combine(planning_date, time(hour=workday_start_hour))
    production_day_index = (completion_slot - 1) // daily_hours
    hour_in_day = ((completion_slot - 1) % daily_hours) + 1
    current = planning_date
    seen = -1
    while True:
        if current.weekday() < 5:
            seen += 1
            if seen == production_day_index:
                return datetime.combine(current, time(hour=workday_start_hour)) + timedelta(
                    hours=hour_in_day
                )
        current += timedelta(days=1)


def _affected_jobs(
    baseline_schedule: Iterable[OptimizedJob],
    schedule: Iterable[OptimizedJob],
) -> tuple[str, ...]:
    baseline = {
        item.order_id: item
        for item in baseline_schedule
        if not item.is_incoming
    }
    affected = []
    for item in schedule:
        if item.is_incoming or item.order_id not in baseline:
            continue
        previous = baseline[item.order_id]
        if (
            item.start_slot != previous.start_slot
            or item.completion_slot != previous.completion_slot
            or item.assigned_workcenter != previous.assigned_workcenter
            or item.overtime_hours != previous.overtime_hours
            or item.setup_hours_before != previous.setup_hours_before
        ):
            affected.append(item.order_id)
    return tuple(sorted(set(affected)))


def _failure(started: float, status: str, diagnostic: str) -> ProductionOptimizationResult:
    return ProductionOptimizationResult(
        feasible=False,
        schedule_found=False,
        solver_status=status,
        runtime_ms=round((perf_counter() - started) * 1000),
        schedule=(),
        affected_job_ids=(),
        tardiness_hours=0,
        overtime_hours=0,
        objective_value=None,
        best_objective_bound=None,
        diagnostic=diagnostic,
    )


def _safe_name(value: str) -> str:
    return "".join(character if character.isalnum() else "_" for character in value)
