"""Generic final-decision policy over computed solver and scenario results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


SAFE_TO_PROMISE = "SAFE_TO_PROMISE"
PROMISE_WITH_CHANGES = "PROMISE_WITH_CHANGES"
DONT_PROMISE_THIS_DATE = "DONT_PROMISE_THIS_DATE"
LOW_CONFIDENCE = "LOW_CONFIDENCE"


class RankedAlternative(Protocol):
    rank: int | None
    reason: str
    automatic_commitment_allowed: bool
    affected_jobs: list[str]


@dataclass(frozen=True)
class DecisionResolution:
    status: str
    reason: str
    affected_orders: list[str]


def resolve_requested_scenario(
    *,
    feasible: bool,
    automatic_commitment_allowed: bool,
    safe_reason: str,
    review_reason: str,
    affected_orders: list[str],
) -> DecisionResolution | None:
    """Resolve an exact request, or defer when alternatives must be generated."""

    if not feasible:
        return None
    if automatic_commitment_allowed:
        return DecisionResolution(
            status=SAFE_TO_PROMISE,
            reason=safe_reason,
            affected_orders=affected_orders,
        )
    return DecisionResolution(
        status=LOW_CONFIDENCE,
        reason=review_reason,
        affected_orders=affected_orders,
    )


def resolve_alternative_scenarios(
    *,
    requested_reason: str,
    evaluated_count: int,
    recommended: RankedAlternative | None,
) -> DecisionResolution:
    """Resolve the final status from ranked, actually solved alternatives."""

    if recommended is None:
        return DecisionResolution(
            status=DONT_PROMISE_THIS_DATE,
            reason=(
                f"{requested_reason} No protected alternative was feasible among the "
                f"{evaluated_count} scenarios evaluated within the configured bounds."
            ),
            affected_orders=[],
        )

    status = (
        PROMISE_WITH_CHANGES
        if recommended.automatic_commitment_allowed
        else LOW_CONFIDENCE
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
    return DecisionResolution(
        status=status,
        reason=reason,
        affected_orders=recommended.affected_jobs,
    )


def status_headline(status: str) -> str:
    return {
        SAFE_TO_PROMISE: "Safe to Promise",
        PROMISE_WITH_CHANGES: "Promise with Changes",
        DONT_PROMISE_THIS_DATE: "Don't Promise This Date",
        LOW_CONFIDENCE: "Low Confidence — Manual Review Required",
    }[status]


def is_safe_decision(status: str) -> bool:
    return status in {SAFE_TO_PROMISE, PROMISE_WITH_CHANGES}
