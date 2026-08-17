# Milestone 1 scheduling formulation

This document preserves the original fixed-workcenter Phase 1 formulation. The active Phase 4
formulation is documented in [`PHASE4_PRODUCTION_OPTIMIZATION.md`](PHASE4_PRODUCTION_OPTIMIZATION.md).

## Scope and units

- Decision horizon: planning date through the latest due date.
- Granularity: one integer production-hour slot.
- Calendar: configurable hours per weekday; weekends have zero capacity.
- Assignment: each job has exactly one fixed workcenter.
- Optimality policy: CP-SAT runs with a configurable timeout, one worker, and a fixed seed.

## Sets and parameters

- `J`: active existing jobs plus the incoming job.
- `M`: workcenters.
- `p_j`: conservatively rounded processing hours.
- `r_j`: first available production-hour slot.
- `d_j`: final production-hour slot on the due date.
- `m_j`: fixed workcenter.
- `w_j`: documented completion weight; existing priority is hard-protected first.

## Variables and constraints

- `start_j`, `end_j`: integer slot variables.
- `interval_j = [start_j, end_j)` with fixed length `p_j`.
- Release window: `start_j >= r_j`.
- Due-date protection: `end_j <= d_j` for every existing and incoming job.
- Capacity: `NoOverlap(interval_j)` for jobs sharing `m_j`.

All due dates are hard constraints in this milestone. No late incumbent is presented as
safe. Before adding the incoming job, the service solves the existing state alone; if it is
already infeasible, it reports that condition rather than blaming the new order.

## Objective

Feasibility is primary. Among feasible schedules, minimize weighted completion:

`sum(1000 × priority_j × end_j)` for existing jobs, plus `end_incoming`.

The factor is not an “AI score”; it is a lexicographic-style implementation device that
keeps existing commitments ahead of the incoming job while all due dates remain hard.

## Result interpretation

- `OPTIMAL` or `FEASIBLE`: requested date can be supported under the stated assumptions.
- `INFEASIBLE` or precheck infeasible: hard release/capacity/due constraints conflict.
- `UNKNOWN`: no feasible incumbent was found within the timeout; never treated as safe.

The original model does not include setup transitions, machine alternatives, overtime,
partial delivery, frozen operations, uncertainty bounds, or any ML-derived duration. Those Phase 4
additions are isolated in `optimizer/production_optimizer.py`; the original scheduler remains for
regression compatibility.
