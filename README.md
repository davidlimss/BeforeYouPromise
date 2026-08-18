# BeforeYouPromise — data-driven promise decision engine

> Know what you can safely promise.

This repository implements one general, traceable decision pipeline:

```text
arbitrary valid production data + one incoming order
                    ↓
prediction + uncertainty + production constraints
                    ↓
requested-scenario CP-SAT solve
                    ↓
ranked solved alternatives when needed
                    ↓
traceable promise decision
```

## Repository status

The approved three-screen manufacturing UI is integrated as a lightweight same-origin frontend;
its layout and design tokens are preserved rather than replaced. The application also includes a
FastAPI backend, canonical data ingestion, immutable production-state representation, OR-Tools
CP-SAT feasibility solver, offline processing-time model comparison, uncertainty-aware inference,
protected production feasibility, and ranked promise alternatives. The initial inspection is in
[`docs/REPOSITORY_INSPECTION.md`](docs/REPOSITORY_INSPECTION.md); the demo-assumption audit and
runtime proof are in [`docs/GENERALITY_AUDIT.md`](docs/GENERALITY_AUDIT.md).

The current Phase 6 evidence, honest readiness assessment, competition plan, and roadmap through
pilot and production are consolidated in
[`docs/STATUS_DAN_ROADMAP.md`](docs/STATUS_DAN_ROADMAP.md).

For the complete current-state summary—features, architecture, data, ML results, API, UI, testing,
risks, and remaining work—see [`docs/PROJECT_SUMMARY.md`](docs/PROJECT_SUMMARY.md).

## Canonical runtime architecture

```text
CSV / XLSX
    ↓
column mapping + validation
    ↓
canonical production records
    ↓
current production state
    ↓
incoming-order feature generation
    ↓
ML duration prediction + uncertainty/OOD guardrails
    ↓
conservative upper-bound duration
    ↓
requested-scenario CP-SAT feasibility
    ↓ unsafe only
algorithmic alternatives + CP-SAT solve + business ranking
    ↓
SAFE_TO_PROMISE / PROMISE_WITH_CHANGES /
DONT_PROMISE_THIS_DATE / LOW_CONFIDENCE
```

- `ai`: canonical ingestion, feature generation, prediction, and uncertainty.
- `optimizer`: production state plus deterministic CP-SAT scheduling.
- `decision`: scenario generation, ranking, and final decision policy.
- `backend/app`: API schemas, local dataset storage, logging, and orchestration.
- `frontend`: presentation only; no decision logic.
- `tests`: deterministic input fixtures, generality properties, and integration checks.

## Canonical data

The schema is documented in [`docs/CANONICAL_SCHEMA.md`](docs/CANONICAL_SCHEMA.md).
Supported uploads are `.csv` and `.xlsx`.

For Phase 1, every current status (`active`, `queued`, `released`, or `pending`) must have:

- fixed `workcenter`;
- positive remaining `processing_time` in production hours;
- valid `release_date` when it differs from the planning date;
- valid hard `due_date`.

Completed and cancelled records may be present but do not consume current capacity. Extra
columns are reported and ignored.

`data/demo/production_jobs.csv` is explicitly simulated and contains only three current jobs.
It is not evidence of industrial performance.

## Feasibility model

The model is documented in [`docs/SCHEDULING_MODEL.md`](docs/SCHEDULING_MODEL.md).

- One integer slot equals one production hour.
- Weekdays have configurable capacity; weekends have zero capacity.
- Each job has one fixed workcenter.
- Release dates, workcenter non-overlap, and due dates are hard constraints.
- Existing jobs are solved before the incoming order is added.
- `UNKNOWN` or timeout without a feasible schedule is never labelled safe.

## Phase 2 offline model comparison

Phase 2 uses a separate eight-row simulated historical file. It performs leakage analysis,
chronological splitting, consistent preprocessing, and comparison of mean, median, linear,
Ridge, random forest, and histogram gradient boosting regressors. Methodology and limitations
are documented in [`docs/PHASE2_MODELING.md`](docs/PHASE2_MODELING.md).

Train and persist artifacts:

```powershell
.\.venv\Scripts\python.exe -m ai.training.run
```

Phase 2 selects and persists the point-prediction model. Phase 3 calibration must be run before
offline inference:

```powershell
.\.venv\Scripts\python.exe -m ai.training.uncertainty_run
.\.venv\Scripts\python.exe -m ai.inference.run --quantity 480 --product-family A --workcenter M1
```

Runtime FastAPI analysis always invokes the persisted model and calibration before scheduling.
The training commands remain offline and never run inside an API request.

## Phase 3 uncertainty-aware inference

Phase 3 adds an 80% leave-one-out residual interval, confidence labels, distribution checks, and
a visible low-confidence fallback. Methodology and limitations are documented in
[`docs/PHASE3_UNCERTAINTY.md`](docs/PHASE3_UNCERTAINTY.md).

Every offline response includes the point estimate, lower and upper bounds, nominal coverage,
confidence label, comparable-row count, triggered guardrails, and warnings. Unseen categories,
strong numeric outliers, insufficient comparable history, or an excessively wide interval force
`LOW` confidence. The fallback requires manual review and exposes the upper interval bound as a
conservative processing-time value.

## Phase 4 production feasibility

Phase 4 connects the uncertainty-aware upper duration bound to the production-state engine. The
optimizer supports current commitments, flexible incoming-resource eligibility, exact setup
transitions when setup data is supplied, optional overtime, completion timestamps,
affected-job comparison, and quantified tardiness. The formulation is documented in
[`docs/PHASE4_PRODUCTION_OPTIMIZATION.md`](docs/PHASE4_PRODUCTION_OPTIMIZATION.md).

Every request uses the ML interval upper bound; the API rejects a manual duration override:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analyze-order \
  -H "Content-Type: application/json" \
  -d '{
    "product_family": "A",
    "quantity": 480,
    "requested_due_date": "2026-08-25",
    "workcenter": "M1",
    "planning_date": "2026-08-17",
    "setup_time_hours": 0,
    "overtime_hours_per_day": 0
  }'
```

`eligible_workcenters` may list alternatives to the primary `workcenter`. Existing jobs retain
their uploaded fixed resource. A `LOW`-confidence ML result can be optimized and inspected, but it
is not returned as safe to promise. Artifact authorization is explicit metadata rather than a
dataset-name check. Missing or denied authorization fails closed while mathematical capacity
feasibility remains visible in `requested_scenario`.

## Phase 5 alternative promise scenarios

When the requested scenario is capacity-infeasible, Phase 5 evaluates a bounded later deadline,
overtime, partial delivery, and explicitly evidence-backed resource reassignment. Feasible
candidates are ranked by protected commitments, on-time quantity, tardiness, overtime, configured
extra cost, and a deterministic tie-break. The policy and limitations are documented in
[`docs/PHASE5_ALTERNATIVE_SCENARIOS.md`](docs/PHASE5_ALTERNATIVE_SCENARIOS.md).

The response distinguishes `SAFE_TO_PROMISE`, `PROMISE_WITH_CHANGES`,
`DONT_PROMISE_THIS_DATE`, and `LOW_CONFIDENCE`. It includes the original requested result, selected
recommendation, ranked evaluations, skipped-scenario reasons, and the exact business ranking rules.

## Approved frontend integration

The browser journey at `/` maps directly to the existing API:

```text
upload CSV/XLSX → review production summary → enter customer order
→ check before promising → decision → recommendation
→ optional alternatives / collapsed technical analysis
```

The UI implements loading, inline validation, safe API errors, empty upload state, all four decision
states, optional alternatives, keyboard focus, and responsive layouts. Technical analysis uses a
native disclosure and is closed by default. Integration details are documented in
[`docs/FRONTEND_INTEGRATION.md`](docs/FRONTEND_INTEGRATION.md).

## Setup and run

Python 3.12 or newer is required. Node.js is used only for frontend unit tests; the application
itself has no Node.js runtime or build requirement.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
uvicorn backend.app.main:app --reload
```

The UI is then available at `http://127.0.0.1:8000`; OpenAPI is at `/docs`.

Docker is optional:

```powershell
docker compose up --build
```

## Exact API flow

Upload current production state:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/production-data \
  -F "file=@data/demo/production_jobs.csv"
```

Analyze an incoming order through the complete prediction-to-decision pipeline:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analyze-order \
  -H "Content-Type: application/json" \
  -d '{
    "product_family": "A",
    "quantity": 500,
    "requested_due_date": "2026-08-18",
    "workcenter": "M1",
    "planning_date": "2026-08-17"
  }'
```

`dataset_id` may be supplied explicitly; otherwise the latest successfully uploaded dataset
is used.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
node --test frontend/tests/*.test.mjs
```

Optional headless-Chrome journey and screenshot QA:

```powershell
.\.venv\Scripts\python.exe scripts\frontend_browser_smoke.py
```

## Phase 6 data and advisory status

The anonymous Kaggle furniture timing source was audited and rejected for training because target
semantics, units, row grain, completion evidence, and lineage remain unresolved. The peer-reviewed
Tremblet FJSP dataset was qualified only for offline, same-environment, plan-level makespan
experiments.

Tremblet artifacts remain `OFFLINE_BENCHMARK_ONLY`. They can provide technical advisory evidence
through an explicit environment adapter, but cannot populate job-processing hours, prune Phase 5
scenarios, or change a promise decision. CP-SAT remains the feasibility authority. See
[`docs/PHASE6C_ADVISORY_AI_ARCHITECTURE.md`](docs/PHASE6C_ADVISORY_AI_ARCHITECTURE.md).

## Current limitations

- No qualified actual-factory processing-duration dataset is present. The public Tremblet source is
  a plan-level benchmark, not evidence of production performance at a partner factory.
- The latest-upload pointer is process-global and not tenant-safe.
- Capacity is uniform per weekday; resource-specific shifts, holidays, and downtime are absent.
- Active jobs are re-sequenced because no frozen execution plan or progress percentage exists.
- Setup times are a single caller-supplied transition duration, and alternate-machine eligibility
  is supplied per request rather than read from a capability master.
- The explanation layer provides capacity arithmetic when that conflict is directly proven;
  other CP-SAT infeasibility uses the solver constraint-family diagnostic.
- Model comparison uses eight simulated historical jobs and a two-row holdout; metrics cannot
  establish production generalization.
- Uncertainty calibration uses the same eight simulated jobs; its nominal 80% interval has no
  claimed formal coverage after model selection.
- Overtime extends every weekday shift and non-preemptive jobs continue through an enabled
  overtime window; shift breaks, partial processing, holidays, and frozen operations remain absent.
- Alternative searches are bounded and test one change lever at a time; partial-delivery lot and
  packaging constraints are not present in the current schema.

## Frontend integration boundary

The approved UI is connected through decision review. There is no combined-lever search,
authentication or tenant separation, commercial approval workflow, production-system write-back,
or automatic customer communication. Selecting a recommendation records only a browser-side note.
The bundled sample artifact is explicitly not authorized for automatic commitments. Replace it
with an artifact trained and governed on representative production history before operational use.
