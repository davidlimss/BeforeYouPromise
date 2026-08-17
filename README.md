# BeforeYouPromise

> Know what you can safely promise.

BeforeYouPromise turns existing make-to-order production records into a pre-commitment
feasibility decision. The first milestone is implemented: upload current jobs, enter one
incoming request, and determine whether its requested date fits without breaking existing
due dates.

This repository started empty. No existing frontend or manufacturing dataset was supplied,
so this milestone intentionally does not invent or redesign a UI. See
[`docs/REPOSITORY_INSPECTION.md`](docs/REPOSITORY_INSPECTION.md).

## Architecture

```text
CSV / XLS / XLSX
      ↓
mapping + validation → canonical production data → data audit
      ↓
completed-job mean/median baseline
      ↓
deterministic production state
      ↓
OR-Tools CP-SAT feasibility
      ↓
plain-language FastAPI response
```

The current code separates exact operational calculations from statistical estimation:

- `ai/preprocessing`: file parsing, aliases, canonicalization, safe validation errors.
- `ai/audit.py`: missingness, duplicates, impossible values, target distribution,
  cardinality, and leakage review.
- `ai/training`: transparent global and product-family mean/median baselines.
- `optimizer`: weekday capacity conversion, production-state construction, and CP-SAT.
- `backend/app`: Pydantic contracts, local content-addressed state, and API orchestration.
- `tests`: pure-logic, solver, ingestion, and upload-to-decision integration tests.

## Dataset and preparation

No real manufacturing data was available. `data/demo/production_jobs.csv` is a labelled
`SIMULATED_DEMO` scenario used only for deterministic verification. Generate its audit and
baseline reports with:

```powershell
.\.venv\Scripts\python.exe -m scripts.generate_demo_reports
```

Outputs are written to `evaluation/reports/data_audit_demo.json` and
`evaluation/reports/baseline_demo.json`. The script always completes the audit before
fitting/evaluating a baseline.

The canonical fields and mapping rules are documented in
[`docs/CANONICAL_SCHEMA.md`](docs/CANONICAL_SCHEMA.md). Extra columns are reported and
ignored; they are never silently used as model features.

## Model methodology

Milestone 1 implements only the required simplest baselines:

- global processing-time mean;
- global processing-time median;
- product-family mean with global fallback;
- product-family median with global fallback.

Baseline comparison uses a chronological holdout ordered by `release_date` (falling back to
`due_date`), and records MAE and RMSE. The live feasibility path uses product-family median.
If the family is unseen or has fewer than two comparable completed jobs, it returns
`LOW_CONFIDENCE`. No model is called “best” from the simulated sample.

## Optimization methodology

The fixed-workcenter CP-SAT formulation is documented in
[`docs/SCHEDULING_MODEL.md`](docs/SCHEDULING_MODEL.md). Release dates, workcenter non-overlap,
and all due dates are hard constraints. The solver is time-limited and deterministic for the
same input and dependency version.

## Decision states

- `SAFE_TO_PROMISE`: the requested date is feasible and existing hard due dates remain safe.
- `DONT_PROMISE_THIS_DATE`: the requested date conflicts with current hard constraints.
- `LOW_CONFIDENCE`: duration/workcenter evidence is insufficient; manual review is required.
- `PROMISE_WITH_CHANGES`: reserved for the later scenario-generation milestone and not emitted yet.

AI recommends; a human decides. The API never accepts an order or contacts a customer.

## Setup

Python 3.12 or newer is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

Run locally:

```powershell
uvicorn backend.app.main:app --reload
```

The default business timezone is `Asia/Jakarta`; change `BYP_TIMEZONE` when deployment
operations use another local calendar.

OpenAPI is available at `http://localhost:8000/docs`.

Docker is also supported:

```powershell
docker compose up --build
```

## API flow

1. Upload operational state:

```bash
curl -X POST http://localhost:8000/api/v1/production-data \
  -F "file=@data/demo/production_jobs.csv"
```

The response includes a `dataset_id`, applied mapping, ignored fields, and full audit. The
latest upload becomes active for the simple MVP flow.

2. Analyze one incoming order:

```bash
curl -X POST http://localhost:8000/api/v1/analyze-order \
  -H "Content-Type: application/json" \
  -d '{
    "product_family": "A",
    "quantity": 500,
    "requested_due_date": "2026-08-21",
    "planning_date": "2026-08-17"
  }'
```

`dataset_id` is optional and defaults to the latest upload. Supplying it explicitly is safer
for reproducible calls.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Coverage includes CSV/XLSX ingestion, Indonesian aliases, schema errors, the data audit,
baseline inference/evaluation, feasible and infeasible CP-SAT cases, low confidence, and the
full API request/response schema.

## Demo scenarios

With planning date 2026-08-17 and the simulated file:

- Family A due 2026-08-21 is the deterministic safe case.
- Family A due 2026-08-18 overloads M1's due window and is the deterministic unsafe case.
- An unseen family returns `LOW_CONFIDENCE`.

Exact outputs are computed at runtime; example values are not hard-coded as decisions.

## Evaluation metrics

The current baseline report contains prediction MAE and RMSE plus solver runtime. Later
milestones will compare FIFO, ML-only, and the proposed integrated system on:

- on-time promise rate;
- total tardiness;
- existing orders affected;
- decision and solver runtime;
- false-safe promise rate.

The exact false-safe formula will be:

`false safe promises / all cases labelled SAFE_TO_PROMISE × 100%`

where a false safe is a safe label whose ground-truth schedule is infeasible or violates a
defined hard guardrail. If there are no safe labels, the rate is reported as undefined—not zero.

## Known MVP limitations

- No real dataset or existing frontend was available for integration.
- Processing time is a simple family median; quantity effects and uncertainty intervals are pending.
- Current `processing_time` is treated as remaining work; percent-complete conversion is not present.
- Each job has one fixed workcenter; eligibility and resource reassignment are pending.
- Weekdays use uniform capacity; shifts, holidays, downtime, frozen work, and setup times are pending.
- The solver re-sequences all active jobs because no frozen execution sequence is provided.
- No overtime, partial delivery, later-date search, cost model, or scenario ranking is implemented yet.
- Local active-dataset state is process-level MVP storage, not tenant-isolated multi-user storage.

## Next development

After this milestone is validated with representative manufacturing data and the existing UI,
the next sequence is: stronger tabular model comparison → conformal/quantile uncertainty →
OOD guardrail → overtime/later-date/partial-delivery scenarios → transparent ranking →
`PROMISE_WITH_CHANGES` explanations → existing UI integration.
