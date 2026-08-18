# Phase 6C advisory AI architecture adaptation

## Final status

**`ADVISORY_ARCHITECTURE_READY`**

This status means the Tremblet estimator can be exercised without representing it as a
job-duration model. It does not authorize AI-generated promises, runtime promise authority, or
Phase 7 decision backtesting.

The governing principle is:

> AI estimates. Solver verifies. Human decides.

## Architecture

```text
Production data + incoming order
               |
               v
        ProductionState
               |
       +----------------+----------------------------+
       |                                             |
       v                                             v
Explicit capability check                 Deterministic scheduling inputs
       |                                             |
       v                                             v
PlanEnvironmentAdapter                          CP-SAT solver
       |                                   (feasibility authority)
       v                                             |
TrembletMakespanEstimator                         Phase 5
  AI_ADVISORY only                     scenario solving and ranking
       |                                             |
       |                                             v
       |                                       DecisionEngine
       |                                             |
       |                                             v
       |                                      Business decision
       |                                             |
       +-------------------> Technical trace <-------+
                                                     |
                                                     v
                                                   Human
```

The advisory branch has no connection to CP-SAT parameters, scenario pruning, scenario ranking,
or final status resolution. Removing the entire advisory branch leaves the business result
unchanged.

## Why direct job-duration integration was rejected

The qualified Tremblet evidence estimates `solver_found_plan_makespan` for one known flexible
job-shop benchmark environment. Its output unit is `native_fjsp_time_unit`. It does not estimate:

- `job_processing_hours`;
- factory elapsed time;
- lead time;
- a duration for an incoming canonical spreadsheet row;
- unseen-factory capacity.

Consequently, no Tremblet estimate is passed into `ProductionJob.processing_hours`, the existing
processing-time predictor, CP-SAT duration variables, or Phase 5 scenarios. There is no conversion
from native FJSP units to hours, minutes, or days.

The existing job-processing-time path remains a distinct subsystem with its existing policy. Phase
6C neither validates that older model with Tremblet data nor changes it.

## Estimator and adapter contracts

`PlanCapacityEstimator` defines three operations:

1. `supports(production_state, incoming_order)` returns an explicit support result;
2. `plan_representation(...)` obtains an ordered, validated plan vector;
3. `estimate(plan_representation)` returns a plan-capacity estimate.

`CapacityEstimate` contains a point estimate, one-sided 95% upper bound, target name, target unit,
environment ID, model version, authorization, warnings, support status, and latency. It contains no
processing-time-hours field.

Support states are:

- `SUPPORTED`;
- `UNSUPPORTED_SCHEMA`;
- `UNKNOWN_ENVIRONMENT`;
- `INSUFFICIENT_FEATURES`;
- `MODEL_UNAVAILABLE`.

### Tremblet environment adapter

`TrembletEnvironmentAdapter` accepts only `ExplicitTrembletPlanContext` with capability ID
`QUALIFIED_TREMBLET_FJSP_PLAN_V1`. The context must name one exact registered environment and
provide every expected lot-size feature by name. The adapter preserves registered ordering and
rejects missing, extra, nonfinite, negative, or dimensionally inconsistent inputs.

The adapter does not inspect machine names to guess an environment, does not infer compatibility
from machine counts, and does not transform arbitrary spreadsheets into benchmark vectors. The
public order API deliberately has no Tremblet environment or lot-vector input.

## Tremblet estimator and artifact governance

`TrembletMakespanEstimator` loads the frozen Phase 6B point model and preprocessor plus the Phase
6B.1 `one_sided_upper_95` calibration margin. Before loading it verifies:

- environment-registry SHA-256;
- model SHA-256;
- preprocessing SHA-256;
- point-model metadata SHA-256;
- Phase 6B.1 safety-calibration SHA-256;
- target name and native unit;
- selected safety method;
- `OFFLINE_BENCHMARK_ONLY` authorization.

The pinned values are in `artifacts/advisory/tremblet/manifest.json`. A missing or changed artifact
returns `MODEL_UNAVAILABLE`; deterministic scheduling continues. None of the Phase 6B or 6B.1
artifacts is rewritten.

## Solver authority and decision invariance

CP-SAT remains the only feasibility authority. Advisory evidence is attached after the solver has
produced its result. `resolve_requested_scenario`, `resolve_alternative_scenarios`, and the Phase 5
ranking implementation receive no advisory argument.

The following invariants are tested:

- solver-only status equals advisory-plus-solver status;
- the recommendation ID is unchanged;
- the ordered scenario IDs, feasibility flags, and ranks are unchanged;
- all generated scenarios still have solver traces;
- an under-estimating AI cannot override the solver;
- an AI upper bound containing a solver observation is only supporting technical evidence;
- unavailable AI does not interrupt CP-SAT.

No scenario candidate is pruned or skipped based on AI. The optional priority experiment was not
implemented.

## Agreement trace and units

The same advisory object appears under `technical.ai_advisory` and
`decision_trace.ai_advisory`. It records:

```json
{
  "available": true,
  "execution_mode": "AI_ADVISORY",
  "support_status": "SUPPORTED",
  "environment_id": "setup_mt6_lot_1_5",
  "predicted_plan_makespan": 432.3971,
  "upper_plan_makespan_bound": 437.1582,
  "target_name": "solver_found_plan_makespan",
  "target_unit": "native_fjsp_time_unit",
  "authorization_status": "OFFLINE_BENCHMARK_ONLY",
  "solver_observed_makespan_unit": "production_hour_slot",
  "agreement_class": "NOT_COMPARABLE"
}
```

The product CP-SAT schedule currently reports production-hour slots. Since no authoritative mapping
to `native_fjsp_time_unit` exists, the normal Tremblet/solver agreement is `NOT_COMPARABLE` and no
error is calculated. The generic agreement function produces `AI_BOUND_CONTAINS_SOLVER_RESULT`,
`AI_UNDER_ESTIMATES`, or `AI_OVER_ESTIMATES` only when both values explicitly share a unit.

Agreement is evidence, never a business decision.

## Graceful degradation and generality

The tested cases are:

| Case | Result |
|---|---|
| Explicit Tremblet-compatible plan | Advisory available; CP-SAT still determines status. |
| Arbitrary canonical spreadsheet | `UNKNOWN_ENVIRONMENT`; no estimate is fabricated. |
| AI upper bound below comparable solver result | `AI_UNDER_ESTIMATES`; solver result and status remain authoritative. |
| AI upper bound contains comparable solver result | Supporting evidence only; status is unchanged. |
| Model, metadata, calibration, or hash unavailable | `MODEL_UNAVAILABLE`; deterministic scheduling continues. |

Graceful degradation does not invent missing deterministic durations. If CP-SAT itself lacks a
required deterministic input, the existing validation/manual-review policy still applies.

## API and frontend impact

The request contract and normal business response fields are unchanged. No public compatibility
flag was added. The only response additions are:

- `technical.ai_advisory`;
- `technical.full_decision_runtime_ms`;
- `decision_trace.ai_advisory`.

Business explanations still come from solver capacity, due-date, setup, and affected-job facts.
They do not say that AI believes an order will be late.

The approved frontend layout is unchanged. Capacity intelligence appears only inside the existing
collapsed **View technical analysis** panel. Unsupported normal data receives a plain unavailable
message. The normal result screen does not display Tremblet terminology or native benchmark units.

## Latency evidence

A local Windows measurement used `setup_mt6_lot_1_5`, six lot-size inputs of 3.0, seed 42, and the
existing demo production state. It is an observational architecture measurement, not a speedup
claim:

| Run | AI advisory | Baseline solver | Requested solver | Full decision |
|---|---:|---:|---:|---:|
| Cold artifact load | 4,633.216 ms | 11 ms | 12 ms | 5,772.161 ms |
| Warm cached estimator | 26.058 ms | 4 ms | 14 ms | 59.531 ms |

The cold result shows that model loading can dominate latency. Phase 6C does not claim that advisory
AI improves end-to-end runtime. The response exposes AI, requested solver, baseline solver, scenario,
and full-decision latency separately.

## Current evidence limitations

- Phase 6B.1 remains calibration-only and has no fresh confirmatory holdout.
- Benchmark evidence is offline, in-instance, plan-level, and environment-specific.
- Edge-support calibration diagnostics remain weaker than normal-support diagnostics.
- The benchmark target is solver-found makespan; per-row status, bound, and gap are unavailable.
- No native-unit mapping to the product CP-SAT time scale exists.
- No actual-factory validation or unseen-factory generalization is established.
- Cold artifact loading is too slow to support a speed claim.

## Conditions for greater future authority

Greater authority would require a separately approved phase with all of the following:

1. a qualified actual-factory plan-level data contract;
2. an authoritative target and unit mapping to the scheduling formulation;
3. fresh blind confirmatory coverage meeting the safety gate in every primary environment and
   predeclared critical slice;
4. external/factory validation, drift monitoring, and failure thresholds;
5. explicit artifact authorization change through governance review;
6. decision backtesting showing no false-safe regression;
7. a new architecture approval describing any proposed decision influence.

None of those conditions is asserted in Phase 6C.

## Final review answers

1. **Can Tremblet be integrated without misrepresentation as a job-duration model?** Yes, through
   the explicit plan-level advisory adapter only.
2. **Can the product run when advisory AI is unavailable?** Yes, when the deterministic inputs
   required by CP-SAT are available.
3. **Can Tremblet advisory AI change `SAFE_TO_PROMISE`, `PROMISE_WITH_CHANGES`, or
   `DONT_PROMISE_THIS_DATE`?** No.
4. **Is CP-SAT still the feasibility authority?** Yes.
5. **Are benchmark units and target semantics preserved?** Yes.
6. **Has any runtime artifact authorization changed?** No; it remains
   `OFFLINE_BENCHMARK_ONLY`.
