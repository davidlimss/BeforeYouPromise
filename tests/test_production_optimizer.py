from __future__ import annotations

from datetime import date

from optimizer.capacity import ProductionJob
from optimizer.production_optimizer import ProductionFeasibilityOptimizer

PLANNING_DATE = date(2026, 8, 17)


def _job(
    order_id: str,
    hours: int,
    due_date: date,
    *,
    workcenter: str = "M1",
    incoming: bool = False,
    setup_family: str | None = "A",
    eligible_workcenters: tuple[str, ...] = (),
    durations: tuple[tuple[str, int], ...] = (),
) -> ProductionJob:
    return ProductionJob(
        order_id=order_id,
        product_family=setup_family or "A",
        quantity=100,
        due_date=due_date,
        workcenter=workcenter,
        processing_hours=hours,
        release_date=PLANNING_DATE,
        is_incoming=incoming,
        setup_family=setup_family,
        eligible_workcenters=eligible_workcenters,
        processing_hours_by_workcenter=durations,
    )


def test_existing_commitment_is_hard_and_incoming_tardiness_is_reported() -> None:
    jobs = (
        _job("EXISTING", 8, date(2026, 8, 18)),
        _job("INCOMING", 12, date(2026, 8, 18), incoming=True),
    )

    result = ProductionFeasibilityOptimizer(timeout_seconds=2).solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )

    assert result.schedule_found is True
    assert result.feasible is False
    assert result.tardiness_hours == 4
    assert result.overtime_hours == 0
    existing = next(job for job in result.schedule if not job.is_incoming)
    incoming = next(job for job in result.schedule if job.is_incoming)
    assert existing.tardiness_hours == 0
    assert incoming.tardiness_hours == 4
    assert incoming.completion_time == "2026-08-19T12:00:00"


def test_optional_overtime_can_make_requested_due_date_feasible() -> None:
    jobs = (
        _job("EXISTING", 8, date(2026, 8, 18)),
        _job("INCOMING", 12, date(2026, 8, 18), incoming=True),
    )

    result = ProductionFeasibilityOptimizer(timeout_seconds=2).solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
        overtime_hours_per_day=2,
    )

    assert result.feasible is True
    assert result.tardiness_hours == 0
    assert result.overtime_hours == 4
    incoming = next(job for job in result.schedule if job.is_incoming)
    assert incoming.completion_time == "2026-08-18T18:00:00"


def test_eligible_resource_assignment_avoids_loaded_workcenter() -> None:
    jobs = (
        _job("EXISTING", 8, PLANNING_DATE, workcenter="M1"),
        _job(
            "INCOMING",
            8,
            PLANNING_DATE,
            incoming=True,
            eligible_workcenters=("M1", "M2"),
            durations=(("M1", 8), ("M2", 8)),
        ),
    )

    result = ProductionFeasibilityOptimizer(timeout_seconds=2).solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )

    assert result.feasible is True
    incoming = next(job for job in result.schedule if job.is_incoming)
    assert incoming.assigned_workcenter == "M2"
    assert incoming.completion_time == "2026-08-17T16:00:00"


def test_setup_transition_consumes_capacity_and_creates_tardiness() -> None:
    jobs = (
        _job("EXISTING-A", 4, PLANNING_DATE, setup_family="A"),
        _job(
            "INCOMING-B",
            4,
            PLANNING_DATE,
            incoming=True,
            setup_family="B",
        ),
    )

    result = ProductionFeasibilityOptimizer(timeout_seconds=2).solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
        setup_time_hours=2,
    )

    assert result.feasible is False
    assert result.tardiness_hours == 2
    incoming = next(job for job in result.schedule if job.is_incoming)
    assert incoming.setup_hours_before == 2
    assert incoming.completion_time == "2026-08-18T10:00:00"


def test_affected_jobs_compare_against_protected_baseline() -> None:
    optimizer = ProductionFeasibilityOptimizer(timeout_seconds=2)
    existing = _job("EXISTING", 8, date(2026, 8, 18))
    baseline = optimizer.solve(
        (existing,),
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )
    incoming = _job("INCOMING", 8, PLANNING_DATE, incoming=True)

    result = optimizer.solve(
        (existing, incoming),
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
        baseline_schedule=baseline.schedule,
    )

    assert result.feasible is True
    assert result.affected_job_ids == ("EXISTING",)
    assert next(job for job in result.schedule if not job.is_incoming).tardiness_hours == 0


def test_same_input_produces_the_same_schedule() -> None:
    jobs = (
        _job("EXISTING", 6, date(2026, 8, 18)),
        _job("INCOMING", 5, date(2026, 8, 18), incoming=True),
    )
    optimizer = ProductionFeasibilityOptimizer(timeout_seconds=2, random_seed=42)

    first = optimizer.solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )
    second = optimizer.solve(
        jobs,
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )

    assert first.solver_status == second.solver_status
    assert first.feasible == second.feasible
    assert first.schedule == second.schedule
    assert first.tardiness_hours == second.tardiness_hours
    assert first.overtime_hours == second.overtime_hours


def test_decreasing_capacity_cannot_turn_an_infeasible_schedule_feasible() -> None:
    jobs = (
        _job("COMMITMENT-X", 8, date(2026, 8, 18)),
        _job("REQUEST-Y", 8, date(2026, 8, 18), incoming=True),
    )
    optimizer = ProductionFeasibilityOptimizer(timeout_seconds=2, random_seed=42)

    results = [
        optimizer.solve(
            jobs,
            planning_date=PLANNING_DATE,
            daily_capacity_hours=capacity,
        )
        for capacity in (8, 7, 6)
    ]

    assert [result.feasible for result in results] == [True, False, False]


def test_adding_a_commitment_cannot_create_capacity() -> None:
    incoming = _job("REQUEST-Z", 8, PLANNING_DATE, incoming=True)
    existing = _job("COMMITMENT-W", 1, PLANNING_DATE)
    optimizer = ProductionFeasibilityOptimizer(timeout_seconds=2, random_seed=42)

    without_existing = optimizer.solve(
        (incoming,),
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )
    with_existing = optimizer.solve(
        (existing, incoming),
        planning_date=PLANNING_DATE,
        daily_capacity_hours=8,
    )

    assert without_existing.feasible is True
    assert with_existing.feasible is False
    assert with_existing.tardiness_hours > without_existing.tardiness_hours
