"""CP-SAT feasibility model for fixed-workcenter production jobs.

Formulation (integer production-hour slots):

* one start/end/interval per job;
* release_j <= start_j and end_j <= due_j are hard constraints;
* intervals assigned to the same workcenter cannot overlap;
* all existing commitments are hard-protected;
* among feasible schedules, weighted completion favors existing high-priority jobs.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from ortools.sat.python import cp_model

from optimizer.capacity import (
    ProductionJob,
    completion_date_for_slot,
    production_hours_before,
    production_hours_through,
)


@dataclass(frozen=True)
class ScheduledJob:
    order_id: str
    workcenter: str
    start_slot: int
    completion_slot: int
    completion_date: str
    is_incoming: bool


@dataclass(frozen=True)
class ScheduleResult:
    feasible: bool
    solver_status: str
    runtime_ms: int
    schedule: tuple[ScheduledJob, ...]
    objective_value: float | None
    best_objective_bound: float | None
    diagnostic: str | None = None


class CPSatScheduler:
    """Solve a deterministic fixed-workcenter feasibility problem."""

    def __init__(self, *, timeout_seconds: float = 5.0, random_seed: int = 42) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        self.timeout_seconds = timeout_seconds
        self.random_seed = random_seed

    def solve(
        self,
        jobs: tuple[ProductionJob, ...] | list[ProductionJob],
        *,
        planning_date,
        daily_capacity_hours: int,
    ) -> ScheduleResult:
        started = perf_counter()
        if not jobs:
            return ScheduleResult(True, "OPTIMAL", 0, (), 0.0, 0.0)

        horizon = max(
            production_hours_through(planning_date, job.due_date, daily_capacity_hours)
            for job in jobs
        )
        if horizon <= 0:
            return self._precheck_failure(started, "All job due dates are before the planning horizon.")

        model = cp_model.CpModel()
        starts: list[cp_model.IntVar] = []
        ends: list[cp_model.IntVar] = []
        intervals_by_workcenter: dict[str, list[cp_model.IntervalVar]] = {}

        for index, job in enumerate(jobs):
            release_slot = production_hours_before(
                planning_date, job.release_date, daily_capacity_hours
            )
            due_slot = production_hours_through(
                planning_date, job.due_date, daily_capacity_hours
            )
            latest_start = due_slot - job.processing_hours
            if latest_start < release_slot:
                return self._precheck_failure(
                    started,
                    (
                        f"Order '{job.order_id}' needs {job.processing_hours} production hours "
                        f"but only {max(0, due_slot - release_slot)} are available in its release-to-due window."
                    ),
                )

            key = f"{index}_{_safe_name(job.order_id)}"
            start = model.new_int_var(release_slot, latest_start, f"start_{key}")
            end = model.new_int_var(release_slot + job.processing_hours, due_slot, f"end_{key}")
            interval = model.new_interval_var(
                start, job.processing_hours, end, f"interval_{key}"
            )
            starts.append(start)
            ends.append(end)
            intervals_by_workcenter.setdefault(job.workcenter, []).append(interval)

        for intervals in intervals_by_workcenter.values():
            model.add_no_overlap(intervals)

        weighted_completion = []
        for index, job in enumerate(jobs):
            protection_weight = 1 if job.is_incoming else 1_000 * job.priority
            weighted_completion.append(protection_weight * ends[index])
        model.minimize(sum(weighted_completion))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.timeout_seconds
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = self.random_seed
        status = solver.solve(model)
        runtime_ms = round((perf_counter() - started) * 1000)
        status_name = solver.status_name(status)

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            diagnostic = (
                "The hard release, workcenter-capacity, and due-date constraints cannot all be satisfied."
                if status == cp_model.INFEASIBLE
                else "No feasible schedule was found within the solver time limit."
            )
            return ScheduleResult(False, status_name, runtime_ms, (), None, None, diagnostic)

        scheduled = tuple(sorted((
            ScheduledJob(
                order_id=job.order_id,
                workcenter=job.workcenter,
                start_slot=solver.value(starts[index]),
                completion_slot=solver.value(ends[index]),
                completion_date=completion_date_for_slot(
                    planning_date,
                    solver.value(ends[index]),
                    daily_capacity_hours,
                ).isoformat(),
                is_incoming=job.is_incoming,
            )
            for index, job in enumerate(jobs)
        ), key=lambda item: (item.order_id, item.is_incoming)))
        return ScheduleResult(
            feasible=True,
            solver_status=status_name,
            runtime_ms=runtime_ms,
            schedule=scheduled,
            objective_value=solver.objective_value,
            best_objective_bound=solver.best_objective_bound,
        )

    @staticmethod
    def _precheck_failure(started: float, diagnostic: str) -> ScheduleResult:
        return ScheduleResult(
            False,
            "PRECHECK_INFEASIBLE",
            round((perf_counter() - started) * 1000),
            (),
            None,
            None,
            diagnostic,
        )


def _safe_name(value: str) -> str:
    return "".join(character if character.isalnum() else "_" for character in value)
