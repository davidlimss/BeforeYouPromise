# Phase 6A-B Tremblet makespan dataset qualification

## Final decision

**Can this dataset serve as a scientifically defensible primary ML benchmark?**

**YES, WITH SCOPE LIMITATIONS.**

Machine-readable label: `QUALIFIED_WITH_SCOPE_LIMITATION`.

The nine setup-enabled Hurink CSVs are qualified as a primary **offline, in-instance, plan-level
makespan benchmark**. They have a peer-reviewed source relationship, an appropriate pre-solve input
and solver-generated target, adequate sample count, clean numeric structure, and a defensible
same-environment prediction task.

This is not qualification as real factory history, per-job processing-time data, physical-hour
evidence, cross-instance evidence, Indonesian manufacturing evidence, or an operational promise
model. The thirteen additional `setupless` CSVs are classified as supplementary robustness data
because their relationship to the paper's main experiment and their generation details are less
fully aligned. No file is authorized for the production runtime in this phase.

No model was trained, fitted, selected, calibrated, or integrated during this qualification.

## Source and provenance

| Field | Recorded value |
|---|---|
| Dataset | [Instances for makespan estimation](https://doi.org/10.5281/zenodo.8081180) |
| Zenodo record / concept | `8081180` / `8081179` |
| Dataset DOI | `10.5281/zenodo.8081180` |
| Creator | David Tremblet, IMT Atlantique |
| Published | 2023-06-26 |
| License | CC BY 4.0 |
| Access | Open |
| Paper | [Makespan estimation in a flexible job-shop scheduling environment using machine learning](https://doi.org/10.1080/00207543.2023.2245918) |
| Authors | David Tremblet, Simon Thevenin, Alexandre Dolgui |
| Journal | *International Journal of Production Research* 62(10), 3654-3670 (2024) |
| Paper-dataset link | The publisher's data-availability statement names Zenodo DOI `10.5281/zenodo.8081180`. |
| Accessed | 2026-08-17 UTC |
| Dataset class | `PEER_REVIEWED_PUBLIC_BENCHMARK` |

The unmodified source is stored under
`data/raw/external/tremblet_makespan/zenodo_8081180/`. The complete download record, URLs,
timestamps, hashes, license, paper identity, and hashes for every embedded CSV are in
`data/provenance/tremblet_makespan.json`.

| Downloaded file | Bytes | Integrity |
|---|---:|---|
| `IJPR_lot-sizes_instance.zip` | 26,141,932 | SHA-256 `8f4ba86ec5c50c69c4897e247452d40fc106c726733be458bd50306e0a2244e0`; MD5 matches Zenodo `25c15b893c5972cc386e6adb34e67ff6`; ZIP CRC pass |
| `zenodo_record_8081180.json` | 4,539 | SHA-256 `6766ce7e52215e455df23efe84d46d0d4bd1495111c0755c646c3e4b5a8cdb4a` |

## Paper and deposit relationship

The paper studies estimating makespan before solving a flexible job-shop scheduling problem in a
setting where quantities vary while the production environment remains fixed. The main published
experiment describes the Hurink `mt06`, `mt10`, and `mt20` environments, each sampled under lot-size
supports `[1,5]`, `[5,20]`, and `[10,40]`. That produces nine paper-aligned datasets.

The downloaded Zenodo archive contains those nine files plus thirteen setupless files covering the
Hurink `mt6`, `mt10`, `mt20` and Brandimarte `mk1` through `mk10` instances. The latter files are
useful public benchmark extensions, but the paper's main reported experimental tables do not
establish the same evidence chain for all thirteen. They are therefore not silently pooled with the
nine primary files.

## What a row represents

One row is one sampled production plan for one fixed FJSP benchmark environment:

- `Lot size for product 0` through `Lot size for product N-1` are the plan quantities;
- routing, operations, unit processing requirements, resource eligibility/flexibility, and setup
  regime are fixed by the CSV's benchmark environment;
- operation requirements scale with lot quantity (`p_ijk = l_i * p^u_ijk` in the paper);
- `Objective value` is the plan makespan returned by IBM ILOG CP Optimizer.

The target is safely named `solver_found_plan_makespan`, with unit
`native_fjsp_time_unit`. It is the maximum completion time across the plan, not an individual job
duration. There is no documented conversion to hours or other physical time.

## Exact corpus profile

The archive contains 22 CSVs and 220,019 rows. Schema is consistent within each dimensionality:
`N` `float64` columns named `Lot size for product i`, followed by one `float64` column named
`Objective value`. Feature dimensionality ranges from 6 to 20. Every target happens to be
integer-valued, though it is serialized as a floating-point value.

Across the complete archive:

- missing numeric cells: **0**;
- non-finite numeric cells: **0**;
- exact duplicate rows: **0**;
- duplicate lot-size vectors within a CSV: **0**;
- constant columns: **0**;
- values outside the filename's documented lot-size support: **0**;
- nonpositive targets: **0**.

The table reports the combined observed feature range within each CSV and the target distribution.
Exact per-column minima, maxima, quantiles, standard deviations, correlations, dtypes, and SHA-256
hashes are preserved in `data/external/tremblet_makespan/qualification_profile.json`.

| CSV | Rows | Features | Regime | Support | Observed feature range | Target min | Target median | Target mean | Target max |
|---|---:|---:|---|---|---|---:|---:|---:|---:|
| `IJPR_(10_40)_mt10.csv` | 10,001 | 10 | setup | 10-40 | 10.0002-39.9993 | 16,858 | 27,936 | 27,855.31 | 35,518 |
| `IJPR_(10_40)_mt20.csv` | 10,001 | 20 | setup | 10-40 | 10.0001-40.0000 | 28,342 | 36,719 | 36,728.91 | 44,948 |
| `IJPR_(10_40)_mt6.csv` | 10,000 | 6 | setup | 10-40 | 10.0004-39.9991 | 968 | 1,653 | 1,649.15 | 2,251 |
| `IJPR_(1_5)_mt10.csv` | 10,001 | 10 | setup | 1-5 | 1.0000-5.0000 | 6,291 | 7,506 | 7,504.76 | 8,682 |
| `IJPR_(1_5)_mt20.csv` | 10,001 | 20 | setup | 1-5 | 1.0000-5.0000 | 10,247 | 11,576 | 11,581.45 | 13,007 |
| `IJPR_(1_5)_mt6.csv` | 10,000 | 6 | setup | 1-5 | 1.0004-5.0000 | 339 | 426 | 425.93 | 517 |
| `IJPR_(5_20)_mt10.csv` | 10,001 | 10 | setup | 5-20 | 5.0001-20.0000 | 11,652 | 16,259 | 16,220.86 | 20,234 |
| `IJPR_(5_20)_mt20.csv` | 10,001 | 20 | setup | 5-20 | 5.0000-19.9996 | 17,775 | 22,627 | 22,637.84 | 26,888 |
| `IJPR_(5_20)_mt6.csv` | 10,000 | 6 | setup | 5-20 | 5.0001-19.9996 | 623 | 943 | 940.78 | 1,230 |
| `IJPR_setupless_(1_5)_mk1.csv` | 10,001 | 10 | setupless | 1-5 | 1.0000-5.0000 | 65 | 125 | 125.34 | 186 |
| `IJPR_setupless_(1_5)_mk10.csv` | 10,001 | 20 | setupless | 1-5 | 1.0000-5.0000 | 413 | 627 | 627.28 | 838 |
| `IJPR_setupless_(1_5)_mk2.csv` | 10,001 | 10 | setupless | 1-5 | 1.0000-5.0000 | 51 | 87 | 86.50 | 121 |
| `IJPR_setupless_(1_5)_mk3.csv` | 10,001 | 15 | setupless | 1-5 | 1.0000-5.0000 | 377 | 618 | 618.21 | 862 |
| `IJPR_setupless_(1_5)_mk4.csv` | 10,001 | 15 | setupless | 1-5 | 1.0000-5.0000 | 117 | 193 | 192.59 | 265 |
| `IJPR_setupless_(1_5)_mk5.csv` | 10,001 | 15 | setupless | 1-5 | 1.0001-5.0000 | 355 | 531 | 531.12 | 738 |
| `IJPR_setupless_(1_5)_mk6.csv` | 10,001 | 10 | setupless | 1-5 | 1.0001-5.0000 | 104 | 195 | 195.21 | 261 |
| `IJPR_setupless_(1_5)_mk7.csv` | 10,001 | 20 | setupless | 1-5 | 1.0000-5.0000 | 266 | 434 | 434.56 | 590 |
| `IJPR_setupless_(1_5)_mk8.csv` | 10,001 | 20 | setupless | 1-5 | 1.0000-4.9999 | 1,098 | 1,601 | 1,601.46 | 2,102 |
| `IJPR_setupless_(1_5)_mk9.csv` | 10,001 | 20 | setupless | 1-5 | 1.0000-5.0000 | 600 | 937 | 936.97 | 1,286 |
| `IJPR_setupless_(1_5)_mt10.csv` | 10,001 | 10 | setupless | 1-5 | 1.0000-5.0000 | 1,684 | 2,965 | 2,942.99 | 3,904 |
| `IJPR_setupless_(1_5)_mt20.csv` | 10,001 | 20 | setupless | 1-5 | 1.0000-5.0000 | 2,244 | 3,318 | 3,319.61 | 4,475 |
| `IJPR_setupless_(1_5)_mt6.csv` | 10,001 | 6 | setupless | 1-5 | 1.0003-5.0000 | 78 | 182 | 182.71 | 260 |

### Row-count discrepancy

Zenodo says each dataset contains 10,000 samples. Only the three setup-enabled `mt6` files contain
exactly 10,000 rows; the other 19 contain 10,001. The extra records are neither missing nor exact
duplicates, and there is no documented “header-like” or sentinel row. Qualification therefore
preserves all 220,019 rows and records the discrepancy rather than inventing a deletion rule.

## Generation and optimality audit

The source relationship supports these conclusions:

1. Lot-size vectors are generated over continuous uniform supports `(1,5)`, `(5,20)`, or `(10,40)`.
2. Each CSV represents a fixed benchmark scheduling environment.
3. CP Optimizer generates the makespan labels.
4. The paper's main setup-enabled experiments use Hurink `mt06` (6 jobs, 6 machines), `mt10`
   (10 jobs, 10 machines), and `mt20` (20 jobs, 5 machines), with operations and eligible-machine
   flexibility fixed while lot sizes change.
5. Sequence-dependent setup times are part of the main paper construction; filenames identify the
   additional deposit files as `setupless`.

The paper reports a **one-hour** solve limit per generated scheduling problem. Its reported average
gaps are 0% for all `mt06` supports; 9.6%, 0%, and 0% for `mt10`; and 29.3%, 21.1%, and 14.9% for
`mt20` across the three supports. The Zenodo description instead says CP Optimizer ran **five hours
per sample**. The archive contains no status, bound, gap, runtime, random seed, or solver log that
can resolve which budget generated each downloaded row.

Consequences:

- downloaded labels are called solver-found makespans, not proven optima;
- a nonzero paper gap is not relabeled or “corrected”;
- the time-budget discrepancy is a qualification limitation;
- the nine main files remain usable for supervised surrogate benchmarking because the target is a
  consistent scheduling outcome, but claims about exact optimal makespan are forbidden.

## Feature and leakage audit

| Variable/source | Classification | Allowed use |
|---|---|---|
| `Lot size for product i` | `INPUT_PLAN_INFORMATION` | Predictor only when the complete planned quantity vector is known before the promise decision. |
| `Objective value` | `SOLVER_GENERATED_TARGET` | Target only; never a predictor or preprocessing input. |
| Filename instance/support/setup fields | `INSTANCE_IDENTIFIER_GROUPING_ONLY` | Dataset selection, grouping, stratification, and reporting; not a shortcut feature for an unseen-instance claim. |
| Product index `i` | Environment-local identifier | Column position inside the same environment; no cross-instance semantic alignment. |
| Solver status/bound/gap/runtime | Absent | Cannot be inferred or used. |
| Routing/resource/setup descriptors | Fixed but absent from rows | Part of environment identity; required explicitly for a future cross-instance representation. |

There are no raw post-solution predictors other than the target. The strong causal relationship
between lot quantities and capacity is legitimate signal, not leakage. Leakage would occur if the
target, a target-derived solver result, or the same environment identity were allowed to bypass the
claimed test boundary.

Any future lower bound, heuristic schedule length, or engineered load statistic must be classified
as algorithm-derived input, computed using only information available before the target solve, and
frozen inside the evaluation pipeline. It is not present in this archive and is not added here.

## Grouping and generalization

There are 13 named base benchmark instances but 22 distinct environment/support/setup CSVs. All
rows in one CSV share the same routing/resource structure and differ only in their lot vector and
resulting scheduling requirement.

These configurations are not structurally interchangeable. Their feature counts and target scales
differ, and the same product index refers to a different job definition in each base instance.
Consequently, an instance label would encode a large part of the target distribution. It is a group
key, not a harmless categorical predictor.

### Regime A — in-instance

A row split inside one CSV tests unseen lot-size combinations for that same fixed environment and
support. This is defensible for a narrow IID surrogate benchmark, subject to a fixed seed and a
separate out-of-distribution test when training is authorized. It is the qualified primary use.

### Regime B — cross-instance

An entire environment must be held out. Randomly pooling rows from multiple CSVs would put every
environment in train and test, so it cannot support cross-instance generalization. More
fundamentally, the CSVs have different dimensions and omit topology, routing, processing-time,
eligibility, flexibility, and setup descriptors. Cross-instance prediction is therefore not
qualified from these files alone.

## Product ML data-contract evaluation

| Contract check | Result | Evidence |
|---|---|---|
| Manufacturing scheduling relevance | Pass | Flexible job-shop plan and capacity problem. |
| Public, versioned acquisition | Pass | Immutable Zenodo record and captured file manifest. |
| Peer-reviewed source relationship | Pass | Publisher data-availability statement links the record. |
| Pre-decision predictors exist | Pass, scoped | Complete lot vector can be known before detailed scheduling. |
| Target is unknown before solve | Pass | Makespan is the outcome of CP Optimizer scheduling. |
| Target meaning | Pass, scoped | Plan makespan; not job duration or elapsed customer lead time. |
| Target physical unit | Limitation | Only native benchmark time units are defensible. |
| Target optimality | Limitation | No row-level status/bound/gap; paper reports nonzero gaps in some environments. |
| Stable row grain | Pass | One lot vector and one plan makespan in a fixed environment. |
| Missing/duplicate/constant data | Pass | None observed in all 220,019 rows. |
| Sample size | Pass | Approximately 10,000 rows per CSV. |
| Reproducible source identity | Pass | Archive, metadata, member hashes, and CRC recorded. |
| Reproducible label generation | Partial | The paper describes the method, but the archive omits base instance matrices, random seeds, full solver configuration, and row-level logs. |
| In-instance split | Pass | Unique lot vectors support a scoped same-environment split. |
| Cross-instance split | Fail from current schema | Variable dimensions and absent environment descriptors. |
| Uncertainty calibration | Pass, scoped | Adequate rows for held-out in-instance calibration; coverage would apply to solver-found labels, not unknown optima or factory outcomes. |
| Final benchmark evaluation | Pass, scoped | Untouched per-CSV holdouts across the nine paper-aligned files; not a pooled cross-instance or industrial test. |
| Current job-duration runtime | Fail | Plan makespan cannot replace individual-job duration. |
| Real-factory representativeness | Fail | Synthetic public benchmark instances, not observed operations. |

Overall result: `QUALIFIED_WITH_SCOPE_LIMITATION`, not a weighted average. The qualification is for
the precise benchmark task, while operational authorization remains denied.

For a later authorized experiment, uncertainty calibration and final evaluation must be disjoint
from model fitting inside each environment. Report coverage against the downloaded solver-found
target explicitly; it must not be described as coverage of the unknown true optimum. The nine
environment results should be shown separately before any aggregate is reported.

## Runtime compatibility

Classification: **C — architecture change required**.

The current BeforeYouPromise chain predicts an incoming job's duration and passes it into CP-SAT.
This candidate predicts the result of scheduling an entire plan. Directly mapping its target to one
incoming job would double count plan capacity and change the product's question.

No adapter or architecture change is implemented here. A future semantically valid path would add
a separate whole-plan input/output contract and use it only for coarse capacity screening, while
retaining the detailed job-level CP-SAT feasibility route. Plant mapping, unit calibration, real
chronological validation, uncertainty calibration, and an explicit authorization gate would still
be mandatory.

## Allowed and forbidden claims

Allowed:

- peer-reviewed public benchmark for synthetic FJSP makespan estimation;
- plan-level capacity-consumption estimation within a fixed benchmark environment;
- approximately 10,000 independently sampled lot configurations per CSV;
- target produced by CP Optimizer under a source-described time budget;
- qualified for offline model comparison after a later explicit training authorization.

Forbidden:

- real-world factory or Indonesian SME training data;
- individual job duration, lead time, or delivery-time prediction;
- minutes/hours without an external calibration;
- proven optimal target for every row;
- cross-instance, cross-factory, or cross-industry generalization;
- production readiness or automatic promise authorization.

## Reproduction

Acquire the immutable record and file:

```powershell
$base = 'data\raw\external\tremblet_makespan\zenodo_8081180'
New-Item -ItemType Directory -Path $base -Force
Invoke-WebRequest `
  -Uri 'https://zenodo.org/api/records/8081180' `
  -OutFile "$base\zenodo_record_8081180.json"
Invoke-WebRequest `
  -Uri 'https://zenodo.org/api/records/8081180/files/IJPR_lot-sizes_instance.zip/content' `
  -OutFile "$base\IJPR_lot-sizes_instance.zip"
```

Reproduce the qualification artifacts without training:

```powershell
.\.venv\Scripts\python.exe scripts\audit_tremblet_makespan.py `
  --archive data\raw\external\tremblet_makespan\zenodo_8081180\IJPR_lot-sizes_instance.zip `
  --metadata data\raw\external\tremblet_makespan\zenodo_8081180\zenodo_record_8081180.json `
  --output data\external\tremblet_makespan\qualification_profile.json `
  --provenance-output data\provenance\tremblet_makespan.json

.\.venv\Scripts\python.exe -m pytest tests\test_tremblet_dataset_audit.py
```

The audit reads the archive in place. It does not extract, clean, drop, impute, split, preprocess,
fit, predict, select, calibrate, or authorize a model.

## Phase boundary

Training remains forbidden in Phase 6A-B. No model artifact, preprocessing artifact, uncertainty
artifact, runtime inference path, optimizer behavior, API route, frontend component, or production
authorization was changed. The existing simulated demonstration artifact retains its prior status.
