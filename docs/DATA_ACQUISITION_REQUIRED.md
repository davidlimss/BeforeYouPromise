# Phase 6 data acquisition required

## Gate result

**Status: STOPPED BEFORE TRAINING — no credible external manufacturing-duration dataset is
available locally.**

The only historical model input in the repository is an eight-row simulated demo file. It is
useful for deterministic pipeline tests, but it is not evidence of industrial generalization and
must remain `SIMULATED_DEMO / NOT AUTHORIZED`. No model was trained, no uncertainty calibration was
rerun, no authorization metadata was changed, and no synthetic rows were added during this Phase 6
intake gate.

This document is the only Phase 6 artifact produced because the requested data-first gate did not
pass.

## Search scope and method

The local inspection was performed on 2026-08-17 (Asia/Jakarta).

| Location | Result |
|---|---|
| `data/` | Contains only demo data, a one-row upload template, and an empty processed-data placeholder. |
| `data/raw/` | Does not exist. |
| `data/external/` | Does not exist. |
| `data/processed/` | Contains only `.gitkeep`. |
| repository `downloads/` | Does not exist. |
| repository `artifacts/` | Does not exist. |
| `ai/artifacts/` | Contains artifacts derived from the eight-row simulated history. |
| `docs/` | Contains schema, architecture, and Phase 1–5 documentation; no external dataset provenance record. |
| `C:\Users\David\Downloads` | 801 visible tabular files and 237 archives were inventoried, excluding dependency trees. Filename and header/early-row scans found no production-duration dataset. Four temporary Excel lock files were unreadable and are not datasets. |
| `D:\Lomba\COMPFEST` outside this repository | Contains commerce, food-rescue, and literature-search data, not manufacturing processing-duration observations. |

Archive member names were inspected without extracting or modifying the archives. The archives
with tabular content contained cybersecurity/network logs, academic-search exports, retail
activity, energy consumption, radio-link experiments, or geospatial/commerce data. The
`stitch_beforeyoupromise_smart_manufacturing_ui.zip` archive is a UI source archive and contains no
training dataset.

A file was not classified as manufacturing data merely because its text contained words such as
“machine,” “production,” or “order.” For example, the matching local files were bibliographic
exports, an OWASP assessment workbook, and presentation schedules. None supplies a measured
production-capacity target.

## Manufacturing-relevant files found in the repository

### Provenance and role summary

| File | Known source | Format | Shape | Classification | Current role | License/provenance |
|---|---|---:|---:|---|---|---|
| `data/demo/historical_processing_times.csv` | Created inside this project as deterministic sample history | CSV | 8 × 10 | `SIMULATED` | Test-only historical input; source of the current deny-authorized sample artifact | The repository README identifies it as simulated. No external source or license applies. SHA-256: `a2ae4cc7e0c239493a6cf50af3a0688b9db81625b040020d2ffa690e478c46c8`. |
| `data/demo/production_jobs.csv` | Created inside this project as a deterministic current-production scenario | CSV | 3 × 10 | `SIMULATED` | `DEMO_INPUT`; operational state, not ML training history | The repository README identifies it as simulated. SHA-256: `dbfb8a32c4edb8b57741f9e4f218e17fe16c95767f5482685e089f415bf604a9`. |
| `data/templates/production_orders_template.csv` | Created inside this project as an ingestion example | CSV | 1 × 10 | `SIMULATED` template | Upload-format example only; not a dataset | No external provenance. SHA-256: `498514cf4ecb3860f0ffc3096e4b79e1c2d15cc00b18c04b0ed1cd11113cf167`. |

`ai/artifacts/processing_time_v1/model_comparison.csv` is a six-row evaluation result, not a
manufacturing dataset. The adjacent model, preprocessing, feature-schema, leakage, metadata, and
uncertainty files all derive from the eight simulated historical rows. Their metadata correctly
sets `automatic_commitment_allowed` to `false`.

### Detailed schema audit

All three CSV inputs use the same canonical columns:

`order_id`, `product_family`, `quantity`, `due_date`, `workcenter`, `status`,
`processing_time`, `release_date`, `setup_family`, `priority`.

The apparent unit of analysis is one order/job assigned to one workcenter. This interpretation is
safe only for these authored demo records; it is not evidence that a future source uses the same
grain.

| Field | Observed storage type | Semantic type | Candidate role |
|---|---|---|---|
| `order_id` | text | identifier / categorical key | Grouping and traceability; never a model feature by default |
| `product_family` | text | categorical | Pre-decision candidate feature |
| `quantity` | integer | numeric | Pre-decision candidate feature; unit is not recorded in the demo data |
| `due_date` | ISO date text | date | Optimizer input; not a duration feature by default |
| `workcenter` | text | categorical | Pre-decision candidate feature and optimizer resource |
| `status` | text | categorical | Training-row eligibility or operational state |
| `processing_time` | integer | numeric, production hours | Completed-row target in historical data; remaining hours in current-production data |
| `release_date` | ISO date text | date | Chronological split key / optimizer release date |
| `setup_family` | text | categorical | Potential pre-decision feature if supported by real data |
| `priority` | integer | ordinal/numeric | Operational policy field; not an intrinsic-duration feature by default |

The overloaded meaning of `processing_time` is important: it is an observed completed duration in
historical rows but remaining work in current-production rows. These roles must never be mixed in a
training table without an explicit field definition.

#### `historical_processing_times.csv`

- Unit of analysis: one simulated completed order/job on one workcenter.
- Possible target: `processing_time`, documented as production hours.
- Categorical fields: `order_id`, `product_family`, `workcenter`, `status`, `setup_family`.
- Numeric fields: `quantity`, `processing_time`, `priority`.
- Date fields: `release_date`, `due_date`.
- Coverage: two product families (`A`, `B`), two workcenters (`M1`, `M2`), four rows per observed
  family/workcenter pair.
- Ranges: quantity 280–520; processing time 6–13 hours; release dates 2026-07-08 through
  2026-07-29; due dates 2026-07-09 through 2026-07-31.
- Missing values: none.
- Exact duplicate rows: 0. Duplicate `order_id` values: 0.
- Suitability: **rejected for credible rebuilding**. Eight authored observations cannot support
  independent train/calibration/final-test evidence or reliable subgroup uncertainty.

#### `production_jobs.csv`

- Unit of analysis: one simulated current order/job commitment on one workcenter.
- Prediction target: none. `processing_time` is already-known remaining capacity, not a completed
  historical outcome.
- Categorical, numeric, and date fields: same canonical fields as above.
- Coverage: three rows; two active and one queued; two workcenters.
- Ranges: quantity 300–500; remaining processing time 8–12 hours; release date 2026-08-17; due
  dates 2026-08-18 through 2026-08-21.
- Missing values: none.
- Exact duplicate rows: 0. Duplicate `order_id` values: 0.
- Suitability: valid deterministic `DEMO_INPUT`, but **must not be used for ML training**.

#### `production_orders_template.csv`

- Unit of analysis: one illustrative current order/job row.
- Prediction target: none; this is a schema example.
- Categorical, numeric, and date fields: same canonical fields as above.
- Missing values: none in its one illustrative row.
- Exact duplicate rows: 0. Duplicate `order_id` values: 0.
- Suitability: upload documentation only, not statistical evidence.

## Exact dataset required to pass the gate

The primary ML task must be supported by observations of **actual production capacity consumed by
a completed job or operation**, using only features available when an incoming order is evaluated.
The preferred sample grain is one completed `order_id`–`workcenter` pair. Operation-level data is
also acceptable when operation identity, route sequence, and parent order/job identifiers allow a
documented aggregation or group-safe operation-level model.

Calendar lead time is not automatically a valid target. A value derived from `actual_end -
actual_start` is acceptable only when waiting, queueing, planned breaks, and downtime are excluded
or explicitly modeled so that the result represents capacity consumption. A deterministic
job-shop instance containing prescribed processing times is useful as an `OPTIMIZER_BENCHMARK`,
but it is not evidence for a learned processing-time predictor. Predictive-maintenance, energy,
sales, or machine-failure data is not a substitute for completed-job duration history.

### Minimum useful columns

| Required field or field set | Requirement | Why it is required |
|---|---|---|
| `order_id` or `job_id` | Stable, non-empty identifier | Traceability, duplicate detection, and group-safe splitting |
| `operation_id` | Required if more than one row can represent an order/job | Establishes the true sample grain and prevents accidental duplicate/operation leakage |
| `product_family` or stable product/routing class | Non-empty, defined in a data dictionary | Comparable-history and categorical modeling |
| `quantity` | Numeric and greater than zero | Core pre-decision workload feature |
| `quantity_uom` | Explicit unit; conversions must be documented | Prevents mixing pieces, kilograms, batches, and other scales |
| `workcenter` or `machine_id` | Stable resource identifier | Capacity alignment and resource-specific history |
| `order_received_at` or `release_at` | Valid timestamp available before the promise decision | Chronological split and realistic prediction moment |
| `status` or completion evidence | Must identify genuinely completed records | Keeps censored/in-progress outcomes out of target training |
| `actual_processing_time` **and** `processing_time_uom` | Positive measured active capacity time | Preferred target representation |
| **or** `actual_start_at`, `actual_end_at`, and pause/downtime fields | Valid timestamps plus sufficient fields to derive active capacity time | Alternative target derivation with waiting and downtime accounted for |
| source-system extract timestamp/version | Recorded for each extract | Reproducibility and late-data audit |

Conditionally required fields are `route_id`, `operation_sequence`, `setup_family`,
`eligible_workcenters`, batch/lot identifier, shift/calendar identifier, and machine/resource
capability fields whenever these concepts affect duration or link multiple records. `due_date` and
committed date are useful for optimizer validation, but are not required predictors and must not be
used to encode the answer indirectly.

### Target contract

- Primary target name after canonicalization: `actual_processing_hours`.
- Unit: productive resource hours as a positive floating-point value.
- Measurement boundary: active time during which the job/operation consumes the assigned
  workcenter's capacity. Setup may be included only if the source consistently includes it and the
  target definition says so.
- Prediction moment: immediately before a customer commitment is assessed.
- Allowed predictors: values recorded and genuinely known at that moment, such as quantity,
  product/routing family, requested resource or eligible resources, known setup family, and known
  order attributes.
- Forbidden predictors: actual completion/end timestamps, actual duration components,
  post-production quality/scrap measurements, realized downtime, actual tardiness, future schedule
  outcomes, or fields populated after work begins.
- Completed records with a missing/zero/negative target are not eligible for model fitting. Their
  counts and rejection reasons must remain in the cleaning report.

### Minimum acceptable characteristics for this rebuild

These are intake thresholds, not guarantees of production readiness:

- At least **1,000 eligible completed samples after cleaning** for the stated unit of analysis, so
  a roughly 70/15/15 split leaves at least 150 calibration and 150 untouched test samples.
- At least **six months of history** with multiple time periods; twelve months or a full operating
  cycle is preferred when seasonality, staffing, or demand mix changes over time.
- At least **100 eligible historical samples for every product-family/workcenter subgroup** on
  which subgroup metrics or normal-confidence automatic behavior will be claimed. Sparse groups
  must remain low confidence or be explicitly pooled using a justified hierarchy.
- The claimed deployment scope must be represented. A dataset from one machine or one product
  class cannot justify claims for unseen workcenters or families.
- Linked rows from the same order, lot, batch, or repeated operation instance must be identifiable
  and kept in one partition.
- Timestamps must support a chronological future-like split. If chronological order is unavailable,
  the provider must explain why and supply another defensible grouping/split key.
- Units, timezone, shift/calendar treatment, status meanings, target measurement, and cancellation/
  rework handling must be documented.
- Missingness, duplicates, outliers, censored jobs, rework, and repeated operations must be retained
  long enough to audit; rows must not be silently deleted to improve metrics.
- Source and license must permit competition use, derivative analysis, and model artifacts. An
  unknown license or an unattributed repost does not pass the gate.
- Prefer actual execution data from MES/ERP/workcenter logs or a public benchmark explicitly
  described by its publisher as real manufacturing execution data. Synthetic or simulation-only
  sources may be retained only under an explicit non-industrial benchmark role.

If fewer observations are available, they may still support a clearly limited research/demo
analysis, but they do not satisfy this project's credible model-rebuild gate without a written,
evidence-based exception and correspondingly restricted authorization.

## Information to record at download or export time

Create an immutable raw directory such as
`data/external/<dataset_slug>/original/` and a provenance record beside it before cleaning. The
record must include at least:

| Metadata field | Required content |
|---|---|
| `dataset_name` | Human-readable name and version/release |
| `source_url` | Direct landing-page URL and, separately, the download URL when available |
| `source_organization_or_authors` | Publisher, company, institution, or named authors |
| `license` | Exact license name/version and license URL or retained license text |
| `download_date` | ISO-8601 timestamp with timezone |
| `original_filename` | Filename exactly as obtained |
| `sha256` | SHA-256 of every original file before transformation |
| `dataset_type` | `REAL`, `PUBLIC_BENCHMARK`, `SIMULATED`, or `UNKNOWN`, supported by source evidence |
| `row_count` / `column_count` | Counts from the untouched original table or each table in a multi-table source |
| `description` | Publisher description, collection process, geography/site, and collection period |
| `intended_usage` | Exactly one of `TRAINING`, `CALIBRATION`, `FINAL_TEST`, `EXTERNAL_VALIDATION`, `OPTIMIZER_BENCHMARK`, or `DEMO_INPUT` |
| `unit_of_analysis` | What one original row represents and all parent/child identifiers |
| `target_definition` | Source field(s), unit, measurement boundary, and any derivation formula |
| `decision_time_availability` | Evidence for when each candidate predictor becomes available |
| `data_dictionary_source` | URL/file for the publisher's schema and code definitions |
| `terms_and_restrictions` | Competition, redistribution, confidentiality, personal-data, and attribution constraints |

Also retain the dataset landing-page citation or snapshot, data dictionary, license file, extraction
query or export instructions, source-system timezone, compression format, and any passwords/access
restrictions. Do not overwrite the original file. Every processed dataset must point back to these
hashes and record its transformation code/version.

Dataset roles must be assigned before modeling and must not be silently mixed. In particular, the
same records cannot serve as both calibration and final-test evidence, and optimizer benchmark
instances cannot be promoted into training observations merely to increase row count.

## Acceptance checklist before any training command is allowed

Training remains prohibited until all items below are answered with evidence:

1. Source organization/authors, original URL, version, download time, SHA-256, and license are
   recorded.
2. The source supports its `REAL` or `PUBLIC_BENCHMARK` classification; the label is not inferred
   from a filename.
3. The actual row grain and all linked order/job/operation identifiers are understood.
4. The capacity-consumption target, unit, inclusion of setup, and removal of wait/downtime are
   unambiguous.
5. Every proposed feature is proven available before the commitment decision.
6. Missingness, duplicates, impossible timestamps, nonpositive quantity/target, inconsistent
   units, outliers, rework, and repeated operations have been profiled without performance-driven
   deletion.
7. A chronological and group-aware train/calibration/final-test split is feasible, with the final
   test untouched until preprocessing, candidate selection, and uncertainty design are frozen.
8. The eligible sample and subgroup counts meet the thresholds above, or a documented exception
   narrows the intended claims and authorization.
9. Each data partition has one explicit usage role, and no record or logically linked group crosses
   roles.
10. The raw source remains immutable and all cleaning transformations can be reproduced.

Once a candidate dataset is supplied, Phase 6 should resume at provenance and schema audit—not at
model fitting. The existing eight-row artifact must remain available as historical audit evidence,
still labelled `SIMULATED_DEMO / NOT AUTHORIZED`, until a separately reviewed artifact is accepted.
