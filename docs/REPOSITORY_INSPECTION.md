# Phase 1 repository inspection — 2026-08-17

The inspection covered every tracked file on clean commit `a9a1db5` before Phase 1 changes.

## 1. Structure

- `backend/app`: FastAPI routes, Pydantic API schemas, configuration, logging, orchestration,
  and content-addressed local dataset storage.
- `ai/preprocessing`: company-column aliases, canonicalization, CSV/Excel parsing, validation.
- `ai/training` and `ai/audit.py`: pre-existing baseline/evaluation work beyond Phase 1.
- `optimizer`: production-state dataclasses, weekday capacity functions, and CP-SAT scheduler.
- `data`: one simulated CSV plus one canonical CSV template.
- `evaluation`, `scripts`: generated audit/baseline reports and their generator.
- `tests`: ingestion, audit/baseline, scheduler, and API tests.
- Root: Python packaging, Dockerfile, Compose file, environment example, and documentation.

## 2. Frontend

No frontend exists. The repository has no `package.json`, frontend framework configuration,
screen, component, or design artifact. Phase 1 therefore makes no frontend change.

## 3. Backend status before Phase 1 correction

FastAPI already exposed:

- `GET /api/v1/health`;
- `POST /api/v1/production-data`;
- `POST /api/v1/analyze-order`.

It used stable JSON errors, structured logs, local persisted canonical CSVs, and CP-SAT. The
analysis route also fitted a product-family median baseline during requests when duration was
missing, which exceeded the requested Phase 1 boundary.

## 4. Datasets before correction

`data/demo/production_jobs.csv` was simulated with 11 rows and these ten columns:

`order_id`, `product_family`, `quantity`, `due_date`, `workcenter`, `status`,
`processing_time`, `release_date`, `setup_family`, `priority`.

Eight rows were completed-job history and three were current jobs. The only other dataset was
a one-row canonical template. No real dataset or XLSX workbook existed.

## 5. AI/model code before correction

The repository contained global and product-family mean/median processing-time baselines,
chronological holdout evaluation, an audit module, and generated JSON metrics. No serialized
model artifact existed. Phase 1 removes this behavior rather than hiding it behind a flag.

## 6. Missing architecture components

- Existing frontend and UI contract.
- Real manufacturing data and real calendars.
- Tenant-isolated storage and concurrent-upload semantics.
- Frozen/in-progress execution state and percent complete.
- Setup transitions and machine eligibility.
- Detailed infeasibility conflict-core extraction.

## 7. Technical risks

- A point-estimate baseline could previously produce a safe decision before uncertainty work.
- The latest uploaded dataset is a process-global pointer.
- Eight-hour weekdays are an assumption, not observed plant capacity.
- Active jobs may be freely re-sequenced because no frozen plan exists.
- The demo is simulated and cannot establish real-world accuracy or performance.
- Generic CP-SAT infeasibility is traceable to constraint families but not always to a minimal
  conflicting order set.

## 8. Phase 1 implementation plan

1. Remove baseline fitting, audit/evaluation artifacts, and ML-only dependencies.
2. Support CSV and XLSX only, with explicit mappings and human-readable validation.
3. Formalize canonical Pydantic production records.
4. Require remaining processing hours for all schedulable jobs; never estimate them.
5. Represent active jobs and per-workcenter remaining load deterministically.
6. Solve the existing state, then existing state plus one fully specified incoming order.
7. Return SAFE/NOT SAFE with computed capacity arithmetic or solver constraint diagnostics.
8. Verify ingestion, state construction, feasible/infeasible scheduling, and the API flow.

Implementation stops before any ML training or inference.
