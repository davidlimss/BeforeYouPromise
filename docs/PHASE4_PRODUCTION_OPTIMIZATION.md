# Phase 4 production feasibility and CP-SAT optimization

## Decision and safety hierarchy

Phase 4 connects the Phase 3 uncertainty-aware duration output to the deterministic production
state and a new CP-SAT formulation. Existing commitments are solved first and are protected by hard
release, resource-capacity, setup-transition, and due-date constraints. The incoming requested due
date is elastic only so an unsuccessful request can return its earliest protected completion and
quantified tardiness; it is feasible only when that tardiness is zero.

Inference always runs once per eligible workcenter. The integer scheduling duration is
`ceil(prediction interval upper bound)`, never the point estimate. A technically feasible result
selected from a `LOW`-confidence prediction remains visible, but the API returns `LOW_CONFIDENCE`
and requires manual review. Artifact authorization is read from generic model and calibration
metadata; absent or denied authorization fails closed. The request contract rejects manual
processing-duration overrides, so every decision follows the same prediction pipeline.

## Sets and parameters

- `J`: current active jobs plus one incoming job;
- `M`: fixed and eligible workcenters;
- `p_jm`: integer processing hours for job `j` on eligible resource `m`;
- `r_j`: release slot;
- `d_j`: due-date capacity slot;
- `f_j`: optional setup family;
- `s`: configured setup hours when adjacent setup families differ;
- `h`: regular daily capacity;
- `o`: optional overtime hours appended to each weekday shift.

Existing jobs retain their uploaded fixed workcenter. Alternative resources are accepted only for
the incoming request through `eligible_workcenters` because the canonical production dataset has no
resource-eligibility field.

## Variables and constraints

- integer `start_j`, `end_j`, and resource-dependent `duration_j`;
- Boolean assignment `x_jm`, with exactly one eligible workcenter selected;
- optional intervals for every eligible job/workcenter pair;
- `NoOverlap` for machine capacity;
- a circuit on every workcenter to define the exact adjacent job sequence;
- sequence precedence `start_k >= end_j + setup_jk` when a selected arc changes setup family;
- hard `start_j >= r_j` for every job;
- hard `end_j <= d_j` for every existing commitment;
- incoming tardiness `T = max(0, end_incoming - d_incoming)`;
- table constraints that count processing and selected-transition hours falling in overtime slots.

No initial machine setup is inferred because the dataset does not contain current machine setup
state. A setup duration has no effect unless both adjacent jobs have non-empty, different
`setup_family` values.

## Objective

The scalar objective implements a bounded lexicographic hierarchy:

1. minimize incoming tardiness;
2. minimize total scheduled overtime;
3. minimize weighted completion, using `1000 * priority` for existing jobs and weight `1` for the
   incoming job.

The weights are computed from model horizon bounds so one hour at a higher tier dominates every
possible lower-tier improvement. Existing due dates remain hard regardless of objective weights.

## Time and overtime interpretation

One slot is one production hour. Weekends are removed from the production timeline. The local shift
starts at `BYP_WORKDAY_START_HOUR` (default 08:00). `overtime_hours_per_day` extends every weekday
shift and defaults to zero.

Intervals are non-preemptive in production-hour time. When overtime is enabled, a job crossing the
regular shift boundary continues into the enabled overtime window; the model does not pause that
job and resume it after the overtime window. Returned overtime includes processing plus selected
setup-transition hours in those overtime slots.

## Result contract

The response includes:

- requested-date feasibility;
- assigned and eligible workcenters;
- point/lower/upper ML evidence and the conservative integer duration;
- completion timestamp;
- changed existing jobs relative to the protected baseline;
- tardiness hours;
- overtime hours;
- setup duration;
- baseline, scenario, and total runtimes;
- solver status, objective, and best bound.

`OPTIMAL` with positive incoming tardiness proves the requested date infeasible under this model.
A late `FEASIBLE` incumbent at timeout is conservatively not safe, but does not prove that an
on-time schedule is impossible. `UNKNOWN` without an incumbent is never safe.

## Stop boundary

Phase 4 evaluates exactly the requested scenario. It does not generate later dates, alternative
quantities, resource recommendations, ranked scenarios, or any other alternatives.

Phase 5 adds those bounded alternatives in
[`PHASE5_ALTERNATIVE_SCENARIOS.md`](PHASE5_ALTERNATIVE_SCENARIOS.md) without changing the Phase 4
constraint hierarchy.
