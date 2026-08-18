# Capacity prediction semantics

## The two prediction problems are different

BeforeYouPromise currently treats an ML estimate as an **individual-job processing duration**. The
estimate, normally an upper uncertainty bound, becomes the duration of an incoming job in the
detailed CP-SAT production-state model. Existing jobs and the incoming job are then scheduled
against workcenter capacity and due dates.

The Tremblet et al. dataset represents a different task: **whole-plan makespan prediction**. One
row supplies the complete lot-size vector for a fixed flexible job-shop environment. Its target is
the makespan returned by a detailed CP Optimizer solve for that entire plan. Makespan is the latest
completion time among all jobs in the plan:

\[
C_{max}=\max_i C_i.
\]

It is therefore a plan-level capacity-consumption measure. It is not the processing duration of
any one job, an operation duration, customer lead time, or a calendar completion timestamp.

| Property | Current runtime | Tremblet benchmark |
|---|---|---|
| Prediction subject | One incoming production job | Complete lot-size plan in one fixed FJSP environment |
| Inputs | Product/order/workcenter attributes | One lot quantity per environment-local product/job |
| Target | Individual-job processing duration | Solver-found plan makespan |
| Target consumer | Detailed CP-SAT scheduler | Coarse plan-capacity or solve-surrogate decision |
| Unit | Runtime duration unit | Native FJSP benchmark time unit |
| Can substitute directly? | — | No |

Feeding the benchmark target to the current runtime as the incoming job's duration would count a
whole plan as one job and then schedule it again. That would be a semantic error, not an adapter.

## Supported benchmark target

The safe target name is `solver_found_plan_makespan`.

- **Definition:** the maximum job completion value returned by IBM ILOG CP Optimizer for the fixed
  benchmark environment and the row's lot-size vector under the source's solve process.
- **Unit:** `native_fjsp_time_unit`. The paper and deposit do not establish a conversion to minutes,
  hours, shifts, or money.
- **Availability:** unknown until the detailed scheduling problem has been solved, so it is a valid
  prediction target for a solve surrogate.
- **Optimality:** not guaranteed row by row. The CSVs contain no solver status, bound, gap, or solve
  time. A solver-produced value must not be renamed `optimal_makespan`.
- **Scope:** plan-level capacity consumption on the represented synthetic FJSP environment.

The lot-size columns are legitimate pre-solve plan information if all quantities are known at the
promise decision. Product index `i` is local to its benchmark environment and has no stable meaning
across different CSVs.

## Generation semantics

Within one CSV, routing, operation sequence, resource eligibility/flexibility, unit processing-time
parameters, and setup regime are fixed. A row varies the lot sizes. The paper defines operation
processing requirements as lot size multiplied by unit processing time, after which CP Optimizer
solves the resulting scheduling problem and writes the returned makespan.

The nine setup-enabled Hurink files (`mt6`, `mt10`, and `mt20` across three lot-size supports) align
with the paper's main experiment design. Thirteen `setupless` files in the deposit extend that
corpus to Hurink and Brandimarte environments. The deposit does not contain the underlying routing,
processing-time, setup matrix, solver log, or row-level optimality evidence needed to reconstruct
each label independently.

There is a source discrepancy that remains unresolved: the published article describes a one-hour
solve limit per scheduling problem, while the Zenodo description says CP Optimizer ran for five
hours per sample. Accordingly, the downloaded values are treated only as **solver-found makespans**.

## Evaluation regimes

### Regime A — in-instance generalization

Train and evaluate within one CSV, separating lot-size rows. This tests whether a model can estimate
new lot configurations for the **same fixed factory abstraction, routing, resources, setup regime,
and sampled lot-size support**. A random row split can be defensible for this narrow IID claim
because no lot vector is duplicated in the archive. A fixed seeded split and an explicit
out-of-support test are still required when training is later authorized.

This is the closer benchmark analogue of deploying one model for one stable plant configuration.
It remains synthetic evidence and does not establish performance in that plant.

### Regime B — cross-instance generalization

This asks whether a model transfers to an unseen FJSP environment. Entire benchmark environments,
not rows, must be held out. A pooled random row split would leak every environment into both train
and test and cannot support the claim.

The downloaded CSV schema is insufficient for a defensible Regime B model:

- feature dimensions range from 6 to 20;
- product indices are environment-local;
- routing, machine eligibility, flexibility, unit processing times, setup matrices, and topology
  descriptors are absent from the rows.

Regime B therefore needs reconstructed instance descriptors or a graph/set representation and
grouped instance-level evaluation. It is not authorized from these CSVs alone.

## Runtime compatibility decision

**C — architecture change required.**

No runtime, optimizer, API, or frontend change is made in Phase 6A-B. If a later phase deliberately
adopts plan-level capacity prediction, the minimum semantically valid addition is a separate
contract:

1. input: a declared environment/version plus the complete plan quantity vector;
2. output: point estimate and calibrated interval for makespan in that environment's native unit;
3. decision use: coarse capacity screening against a matching planning horizon;
4. detailed path: keep the existing job-level CP-SAT feasibility check separate;
5. deployment gate: require plant-specific environment mapping, physical time-unit calibration,
   chronological real-data validation, and explicit authorization.

The output must never be decomposed into per-job durations without a separate, supported model.

## Claim boundary

Allowed:

- “The system was benchmarked on a peer-reviewed public flexible job-shop makespan dataset.”
- “The benchmark evaluates plan-level makespan estimation for new lot-size combinations in a
  fixed synthetic scheduling environment.”
- “The target was generated by CP Optimizer and may be time-limited rather than proven optimal.”

Forbidden:

- “Trained on real factory data.”
- “Predicts actual job duration in hours.”
- “Generalizes to Indonesian manufacturing SMEs.”
- “Cross-factory or cross-instance generalization is proven.”
- “Production-ready for automatic customer commitments.”
- “Every target is the optimal makespan.”

These boundaries remain in force even if a later model obtains low numerical error.
