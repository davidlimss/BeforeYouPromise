from __future__ import annotations

from datetime import date

from optimizer.capacity import ProductionJob
from optimizer.scheduler import CPSatScheduler


def _job(order_id: str, hours: int, due: date, incoming: bool = False) -> ProductionJob:
    return ProductionJob(
        order_id=order_id,
        product_family="A",
        quantity=100,
        due_date=due,
        workcenter="M1",
        processing_hours=hours,
        release_date=date(2026, 8, 17),
        is_incoming=incoming,
    )


def test_requested_scenario_is_feasible_when_capacity_exists() -> None:
    jobs = (
        _job("EXISTING-1", 8, date(2026, 8, 18)),
        _job("INCOMING", 7, date(2026, 8, 18), incoming=True),
    )

    result = CPSatScheduler(timeout_seconds=2).solve(
        jobs,
        planning_date=date(2026, 8, 17),
        daily_capacity_hours=8,
    )

    assert result.feasible is True
    assert result.solver_status in {"OPTIMAL", "FEASIBLE"}
    assert len(result.schedule) == 2


def test_requested_scenario_is_infeasible_when_due_window_is_overloaded() -> None:
    jobs = (
        _job("EXISTING-1", 8, date(2026, 8, 18)),
        _job("INCOMING", 12, date(2026, 8, 18), incoming=True),
    )

    result = CPSatScheduler(timeout_seconds=2).solve(
        jobs,
        planning_date=date(2026, 8, 17),
        daily_capacity_hours=8,
    )

    assert result.feasible is False
    assert result.solver_status == "INFEASIBLE"


def test_solver_variables_do_not_collide_when_incoming_id_matches_existing() -> None:
    jobs = (
        _job("SAME-ID", 4, date(2026, 8, 18)),
        _job("SAME-ID", 4, date(2026, 8, 18), incoming=True),
    )

    result = CPSatScheduler(timeout_seconds=2).solve(
        jobs,
        planning_date=date(2026, 8, 17),
        daily_capacity_hours=8,
    )

    assert result.feasible is True
    assert len(result.schedule) == 2
    assert sum(job.is_incoming for job in result.schedule) == 1
