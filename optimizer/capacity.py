"""Deterministic production-state construction and work-calendar utilities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil

import pandas as pd

from ai.preprocessing.schema import ACTIVE_STATUSES


@dataclass(frozen=True)
class ProductionJob:
    order_id: str
    product_family: str
    quantity: float
    due_date: date
    workcenter: str
    processing_hours: int
    release_date: date
    priority: int = 1
    is_incoming: bool = False
    setup_family: str | None = None
    eligible_workcenters: tuple[str, ...] = ()
    processing_hours_by_workcenter: tuple[tuple[str, int], ...] = ()

    def resource_options(self) -> tuple[str, ...]:
        """Return deterministic eligible resources, retaining fixed-workcenter compatibility."""

        return self.eligible_workcenters or (self.workcenter,)

    def processing_hours_for(self, workcenter: str) -> int:
        """Return resource-specific duration when supplied, otherwise the fixed duration."""

        by_workcenter = dict(self.processing_hours_by_workcenter)
        return by_workcenter.get(workcenter, self.processing_hours)


@dataclass(frozen=True)
class WorkcenterState:
    workcenter: str
    active_order_ids: tuple[str, ...]
    remaining_processing_hours: int


@dataclass(frozen=True)
class ProductionState:
    planning_date: date
    active_jobs: tuple[ProductionJob, ...]
    workcenters: tuple[WorkcenterState, ...]
    daily_capacity_hours: int


class ProductionStateError(ValueError):
    """Current production data cannot form a deterministic scheduling state."""


class ProductionStateBuilder:
    """Build exact scheduling inputs independently from the optimizer."""

    def __init__(self, daily_capacity_hours: int = 8) -> None:
        if daily_capacity_hours <= 0:
            raise ValueError("daily_capacity_hours must be positive.")
        self.daily_capacity_hours = daily_capacity_hours

    def build(
        self,
        frame: pd.DataFrame,
        *,
        planning_date: date,
    ) -> ProductionState:
        active = frame.loc[frame["status"].isin(ACTIVE_STATUSES)].copy()
        jobs: list[ProductionJob] = []
        for row in active.to_dict(orient="records"):
            raw_duration = row.get("processing_time")
            if pd.isna(raw_duration):
                raise ProductionStateError(
                    f"Active order '{row['order_id']}' has no remaining processing time."
                )

            raw_release = row.get("release_date")
            release = planning_date if pd.isna(raw_release) else _as_date(raw_release)
            jobs.append(
                ProductionJob(
                    order_id=str(row["order_id"]),
                    product_family=str(row["product_family"]),
                    quantity=float(row["quantity"]),
                    due_date=_as_date(row["due_date"]),
                    workcenter=str(row["workcenter"]),
                    processing_hours=ceil(float(raw_duration)),
                    release_date=max(release, planning_date),
                    priority=max(1, int(row.get("priority") or 1)),
                    setup_family=_optional_text(row.get("setup_family")),
                )
            )

        workcenters = tuple(
            WorkcenterState(
                workcenter=workcenter,
                active_order_ids=tuple(
                    sorted(job.order_id for job in jobs if job.workcenter == workcenter)
                ),
                remaining_processing_hours=sum(
                    job.processing_hours for job in jobs if job.workcenter == workcenter
                ),
            )
            for workcenter in sorted({job.workcenter for job in jobs})
        )

        return ProductionState(
            planning_date=planning_date,
            active_jobs=tuple(jobs),
            workcenters=workcenters,
            daily_capacity_hours=self.daily_capacity_hours,
        )


def production_hours_through(
    planning_date: date,
    due_date: date,
    daily_capacity_hours: int,
) -> int:
    """Return weekday production hours from planning date through due date, inclusive."""

    if due_date < planning_date:
        return 0
    business_days = sum(
        1
        for offset in range((due_date - planning_date).days + 1)
        if (planning_date + timedelta(days=offset)).weekday() < 5
    )
    return business_days * daily_capacity_hours


def production_hours_before(
    planning_date: date,
    release_date: date,
    daily_capacity_hours: int,
) -> int:
    """Return production-hour slots strictly before the release date."""

    if release_date <= planning_date:
        return 0
    business_days = sum(
        1
        for offset in range((release_date - planning_date).days)
        if (planning_date + timedelta(days=offset)).weekday() < 5
    )
    return business_days * daily_capacity_hours


def completion_date_for_slot(
    planning_date: date,
    completion_slot: int,
    daily_capacity_hours: int,
) -> date:
    """Convert a one-based completion slot to its calendar production date."""

    if completion_slot <= 0:
        return planning_date
    production_day_index = (completion_slot - 1) // daily_capacity_hours
    current = planning_date
    seen = -1
    while True:
        if current.weekday() < 5:
            seen += 1
            if seen == production_day_index:
                return current
        current += timedelta(days=1)


def _as_date(value: object) -> date:
    if isinstance(value, date):
        return value
    return pd.Timestamp(value).date()


def _optional_text(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None
