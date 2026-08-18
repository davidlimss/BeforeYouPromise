"""Transport-independent contracts for non-authoritative capacity estimates."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol, TypeVar

from optimizer.capacity import ProductionState

ADVISORY_EXECUTION_MODE = "AI_ADVISORY"


class SupportStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED_SCHEMA = "UNSUPPORTED_SCHEMA"
    UNKNOWN_ENVIRONMENT = "UNKNOWN_ENVIRONMENT"
    INSUFFICIENT_FEATURES = "INSUFFICIENT_FEATURES"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"


class AgreementClass(StrEnum):
    AI_BOUND_CONTAINS_SOLVER_RESULT = "AI_BOUND_CONTAINS_SOLVER_RESULT"
    AI_UNDER_ESTIMATES = "AI_UNDER_ESTIMATES"
    AI_OVER_ESTIMATES = "AI_OVER_ESTIMATES"
    NOT_COMPARABLE = "NOT_COMPARABLE"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"


@dataclass(frozen=True)
class SupportResult:
    status: SupportStatus
    reason: str
    environment_id: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def supported(self) -> bool:
        return self.status is SupportStatus.SUPPORTED


@dataclass(frozen=True)
class PlanRepresentation:
    environment_id: str
    feature_names: tuple[str, ...]
    feature_values: tuple[float, ...]
    target_name: str
    target_unit: str
    capability_id: str


@dataclass(frozen=True)
class CapacityEstimate:
    point_estimate: float
    upper_bound: float
    target_name: str
    target_unit: str
    confidence_or_support_status: str
    environment_id: str
    model_version: str
    authorization_status: str
    warnings: tuple[str, ...]
    latency_ms: float
    artifact_hashes_verified: bool = False


@dataclass(frozen=True)
class AdvisoryEvidence:
    available: bool
    support_status: SupportStatus
    message: str
    environment_id: str | None = None
    point_estimate: float | None = None
    upper_bound: float | None = None
    target_name: str | None = None
    target_unit: str | None = None
    model_version: str | None = None
    authorization_status: str | None = None
    warnings: tuple[str, ...] = ()
    latency_ms: float = 0.0
    artifact_hashes_verified: bool = False
    solver_observed_makespan: float | None = None
    solver_observed_makespan_unit: str | None = None
    ai_absolute_error: float | None = None
    ai_upper_bound_contains_solver_result: bool | None = None
    agreement_class: AgreementClass = AgreementClass.AI_UNAVAILABLE
    execution_mode: str = ADVISORY_EXECUTION_MODE

    @classmethod
    def unavailable(cls, support: SupportResult, *, latency_ms: float = 0.0) -> AdvisoryEvidence:
        return cls(
            available=False,
            support_status=support.status,
            message=support.reason,
            environment_id=support.environment_id,
            warnings=support.warnings,
            latency_ms=latency_ms,
            agreement_class=AgreementClass.AI_UNAVAILABLE,
        )

    @classmethod
    def from_estimate(cls, estimate: CapacityEstimate) -> AdvisoryEvidence:
        return cls(
            available=True,
            support_status=SupportStatus.SUPPORTED,
            message=(
                "Advisory plan-capacity estimate is available. CP-SAT remains the "
                "feasibility authority."
            ),
            environment_id=estimate.environment_id,
            point_estimate=estimate.point_estimate,
            upper_bound=estimate.upper_bound,
            target_name=estimate.target_name,
            target_unit=estimate.target_unit,
            model_version=estimate.model_version,
            authorization_status=estimate.authorization_status,
            warnings=estimate.warnings,
            latency_ms=estimate.latency_ms,
            artifact_hashes_verified=estimate.artifact_hashes_verified,
            agreement_class=AgreementClass.NOT_COMPARABLE,
        )


class IncomingOrder(Protocol):
    order_id: str
    product_family: str
    quantity: float
    workcenter: str


PlanContextT_contra = TypeVar("PlanContextT_contra", contravariant=True)


class PlanEnvironmentAdapter(Protocol[PlanContextT_contra]):
    """Explicitly map only a proven environment capability into a plan vector."""

    def supports(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
        context: PlanContextT_contra | None,
    ) -> SupportResult: ...

    def adapt(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
        context: PlanContextT_contra | None,
    ) -> PlanRepresentation: ...


class PlanCapacityEstimator(Protocol):
    def supports(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
    ) -> SupportResult: ...

    def plan_representation(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
    ) -> PlanRepresentation: ...

    def estimate(self, plan_representation: PlanRepresentation) -> CapacityEstimate: ...


def attach_solver_observation(
    advisory: AdvisoryEvidence,
    *,
    solver_observed_makespan: float | None,
    solver_unit: str | None,
) -> AdvisoryEvidence:
    """Add technical agreement evidence without influencing a solver decision."""

    if not advisory.available:
        return replace(
            advisory,
            solver_observed_makespan=solver_observed_makespan,
            solver_observed_makespan_unit=solver_unit,
            agreement_class=AgreementClass.AI_UNAVAILABLE,
        )
    if solver_observed_makespan is None or solver_unit is None:
        return replace(advisory, agreement_class=AgreementClass.NOT_COMPARABLE)
    if advisory.target_unit != solver_unit:
        return replace(
            advisory,
            solver_observed_makespan=solver_observed_makespan,
            solver_observed_makespan_unit=solver_unit,
            agreement_class=AgreementClass.NOT_COMPARABLE,
        )

    assert advisory.point_estimate is not None
    assert advisory.upper_bound is not None
    contains = solver_observed_makespan <= advisory.upper_bound
    absolute_error = abs(advisory.point_estimate - solver_observed_makespan)
    if contains:
        agreement = AgreementClass.AI_BOUND_CONTAINS_SOLVER_RESULT
    elif advisory.point_estimate < solver_observed_makespan:
        agreement = AgreementClass.AI_UNDER_ESTIMATES
    else:
        agreement = AgreementClass.AI_OVER_ESTIMATES
    return replace(
        advisory,
        solver_observed_makespan=solver_observed_makespan,
        solver_observed_makespan_unit=solver_unit,
        ai_absolute_error=absolute_error,
        ai_upper_bound_contains_solver_result=contains,
        agreement_class=agreement,
    )
