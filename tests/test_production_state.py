from __future__ import annotations

from datetime import date
from pathlib import Path

from ai.preprocessing.ingestion import read_operational_file
from optimizer.capacity import ProductionStateBuilder


def test_production_state_contains_only_current_jobs_and_workcenter_loads() -> None:
    source = Path("data/demo/production_jobs.csv")
    frame = read_operational_file(source.name, source.read_bytes()).frame

    state = ProductionStateBuilder(daily_capacity_hours=8).build(
        frame,
        planning_date=date(2026, 8, 17),
    )

    assert len(state.active_jobs) == 3
    assert state.daily_capacity_hours == 8
    assert state.workcenters[0].workcenter == "M1"
    assert state.workcenters[0].active_order_ids == ("ORD-1001", "ORD-1002")
    assert state.workcenters[0].remaining_processing_hours == 20
    assert state.workcenters[1].workcenter == "M2"
    assert state.workcenters[1].remaining_processing_hours == 10
    assert {job.order_id: job.setup_family for job in state.active_jobs} == {
        "ORD-1001": "A",
        "ORD-1002": "A",
        "ORD-2001": "B",
    }
