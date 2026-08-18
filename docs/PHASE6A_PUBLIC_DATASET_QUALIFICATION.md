# Phase 6A public dataset qualification

## Decision

**Candidate A — Kaggle `engamohammed/production-timing`: `NOT QUALIFIED` for ML training.**

The source is relevant to furniture manufacturing and has enough rows to justify inspection, but it
does not currently pass the product's processing-duration data contract. The decision is not based
on poor model performance; no model was trained. It is based on unresolved target semantics, absent
units and completion evidence, ambiguous row grain, contradictory file relationships, and
insufficient source provenance.

The candidate may be re-reviewed if the uploader or an authoritative data dictionary resolves the
blocking questions below. Until then, its model usage is `NONE_NOT_QUALIFIED`; it is not assigned
to training, calibration, final test, or external validation.

## Acquisition record

| Field | Recorded value |
|---|---|
| Source | `https://www.kaggle.com/datasets/engamohammed/production-timing` |
| Kaggle owner/uploader | Abdelrahman Elsaraf (`engamohammed`) |
| Version | 14 |
| Source last updated | 2024-04-27T06:52:12.03Z |
| Download time | 2026-08-17T09:17:37.2201577Z |
| License reported by Kaggle | CC0: Public Domain |
| Original archive | `data/external/production_timing_kaggle/v14/original/production-timing-v14.zip` |
| Archive bytes | 300,012 compressed; 3,343,323 uncompressed CSV bytes |
| Archive SHA-256 | `faca129aee76f76afef509d1fe48282f403f6c471f127ca1c472543adf30fa22` |
| ZIP integrity | Pass |
| Captured API metadata | `data/external/production_timing_kaggle/v14/original/kaggle-metadata-v14.json` |
| Dataset classification | `UNKNOWN` |
| ML contract | `NOT_QUALIFIED` |

Kaggle's data card calls the source actual production time from a furniture factory, while its field
description calls `Time` “required time.” It describes `Posting Date` as the date a transfer is
posted in the system. The factory, extraction system, time unit, quantity unit, collection process,
and a supporting paper or organization are not identified. The license is sufficient for use, but
licensing does not resolve authenticity or semantic fitness.

## File-level audit

### `data actual time work 2023.csv`

| Property | Result |
|---|---:|
| Rows × columns | 11,033 × 10 |
| SHA-256 | `50dd297765bc26c22fcabb4504bf6547fa8e0b6ad255c55e2c703c6960fa9a51` |
| Date coverage | 2023-01-30 to 2023-12-31; 150 unique posting dates |
| Unique orders | 3,990 |
| Unique items | 120 |
| Departments | 7 |
| Missing cells | 0 |
| Exact duplicate rows | 0 |
| Nonpositive `Time` | 3 zero, 0 negative |
| Nonpositive `Quantity` | 0 |
| Positive-time/quantity rows | 11,030 |

Columns:

`Posting Date`, `Order No.`, `Item`, `Quantity`, `Department`, `Time`, `Direct Cost`,
`Overhead Cost`, `Departement Code`, `Sales order`.

Apparent grain is one order–department summary, because an `Order No.`–`Department` pair is unique.
It is not proven to be one completed operation: there is no operation ID, operation sequence,
completion status, start timestamp, end timestamp, or active-time boundary. Of 3,990 orders, 3,203
have multiple department rows, 1,676 span multiple posting dates, 418 point to multiple sales-order
values, and three have multiple item descriptions.

`Time` ranges from 0 to 10,000, with median 12 and 99th percentile 500. The unit is missing. The
file has no `Work center Number`; `Departement Code` is not a reliable substitute because 10,767 of
11,033 rows simply contain `PRODUCTION` and the remaining codes do not map one-to-one to
`Department`.

There are 462 observed item–department groups, but only 27 contain at least 100 valid rows. This
supports possible restricted subgroup analysis after clarification, not broad confidence across
all observed products and resources.

### `production_timing.csv`

| Property | Result |
|---|---:|
| Rows × columns | 33,989 × 8 |
| SHA-256 | `43994b6724fac23895ccff63a76d69121f717e351e704e9dc698181815253252` |
| Date coverage | 2023-01-01 to 2023-12-31; 187 unique posting dates |
| Unique orders | 4,668 |
| Unique items | 73 |
| Workcenter numbers | 33 |
| Departments | 6 |
| Missing cells | 0 |
| Exact duplicate rows | 2,330 |
| Nonpositive `Time` | 16,704 zero and 184 negative |
| Nonpositive `Quantity` | 320 zero and 16 negative |
| Positive-time/quantity rows | 16,816 |

Columns:

`Posting Date`, `Order No.`, `Work center Number`, `Department`, `Item`, `Time`, `Quantity`,
`Sales order`.

This file behaves like a transaction/transfer ledger, not an immediately valid sample table. There
are 7,095 repeated order–department groups covering 28,655 rows. Of 4,668 orders, 2,888 have
multiple item values, 2,885 have multiple quantities, 2,924 have multiple sales-order values, and
3,159 span multiple posting dates. This contradicts the data-card statement that one production
order has one item unless undocumented component/material transactions explain the rows.

The data card says zero `Time` can mean either “no need” or “not recorded.” Those are different
states and cannot be safely collapsed. Negative time/quantity may represent reversals or corrections,
but no transaction ID, reversal flag, or aggregation rule is supplied. Removing duplicates or
nonpositive rows would therefore be an invented cleaning policy.

### Relationship between the files

- They share 3,980 order numbers.
- They have zero exact matches on the common seven-column business key.
- After normalizing only the obvious department-name variants, 4,524 of the 11,033 “actual” rows
  have an order–department match in `production_timing.csv`.
- Summing or taking the maximum raw `Time` by order and department reproduces only about 2–3% of
  matched “actual” `Time` values.
- No source documentation explains whether the first file is a cleaned extract, a separately
  measured table, or a later costing summary.

The files must not be joined, aggregated, or treated as interchangeable until that lineage is
documented.

## ML data-contract evaluation

| Contract check | Result | Evidence |
|---|---|---|
| Manufacturing relevance | Pass | Furniture orders move through production departments. |
| Public acquisition and license | Pass | Kaggle version 14; metadata reports CC0. |
| Verifiable `REAL` or established public-benchmark provenance | Fail | Only the uploader's claim is available; originating factory and collection method are absent. |
| Target represents unknown realized capacity consumption | Fail | `Time` is called both actual and required; there is no measurement definition. |
| Target unit | Fail | No minutes/hours or other unit is documented. |
| Quantity unit | Fail | Quantity values include decimals, but their physical unit is absent. |
| Target unavailable before the promise decision | Fail / unresolved | “Required time” may be a pre-existing standard or planned value, which would make prediction unnecessary or circular. |
| Active time separated from waiting/downtime | Fail | No start/end, pause, downtime, shift, or elapsed/active distinction exists. |
| Completed-observation evidence | Fail | No completion status or terminal event is available; packing appears for only 2,118 of 4,668 raw orders. |
| Stable unit of analysis | Fail | The raw file contradicts the stated one-item-per-order grain; operation IDs and sequence are absent. |
| Workcenter/resource identity | Partial | Present in the raw file, absent from the “actual” file. |
| Pre-decision product and workload features | Partial | Item, quantity, and department exist, but their availability timing and units are not documented. |
| Sufficient total sample count | Pass numerically | 11,030 positive “actual” rows across 3,990 orders. |
| Sufficient history duration | Pass numerically | Approximately eleven months in the “actual” file. |
| Defensible chronological/group split | Fail / unresolved | Posting date is a transfer-posting event, not an order-received timestamp; linked orders span dates. |
| Reproducible transformation from raw to target table | Fail | No join/aggregation lineage connects the two CSVs. |

Passing row-count and date-span checks cannot compensate for an undefined target. The overall result
is therefore `NOT_QUALIFIED`, not a weighted average of passed and failed checks.

## Leakage and invalid-feature analysis

- `Direct Cost` and `Overhead Cost` are postulated output/costing fields and must not be predictors.
  In the positive-time table their correlations with `Time` are approximately 0.945 and 0.958, and
  many department-specific rows use near-constant cost-per-time rates. They likely encode the
  target directly or are calculated from it.
- `Order No.` is an identifier and strongly follows calendar progression in the “actual” file. It
  must be a grouping key, not a numeric feature.
- `Posting Date` is an event after or during routing according to the data card. It may be used only
  as a provisional split key after its timing is clarified; it is not a safe prediction feature.
- `Sales order` is a high-cardinality link and is inconsistent within hundreds or thousands of
  production orders. It is a grouping/lineage candidate, not a model feature.
- `Department` or route may be a legitimate pre-decision feature only if the routing is known when
  the customer promise is checked.
- Costs, completion/packing events, realized downstream routes, and any record written after
  production begins cannot be used to predict earlier operations.

## Exact clarifications required for requalification

1. Identify the originating factory or authoritative organization and explain how the two files
   were extracted.
2. Define `Time`: actual active machine/labor time, elapsed lead time, estimated standard time, or
   planned required time.
3. State the `Time` unit and whether setup, waiting, breaks, downtime, rework, and parallel work are
   included.
4. State the `Quantity` unit and explain fractional, zero, and negative values.
5. Explain exactly what one raw row represents and provide a transaction/operation identifier and
   reversal/correction semantics if available.
6. Explain why one order can contain multiple items, quantities, sales orders, and repeated
   workcenters despite the stated one-item-per-order rule.
7. Document how `data actual time work 2023.csv` is derived from `production_timing.csv`, or confirm
   that it is a separate source.
8. Provide order-created/received time, completion status, and operation sequence, or explain a
   defensible proxy for prediction-time and chronological splitting.
9. Confirm which item, quantity, route, department, and workcenter attributes are known before a
   customer promise is made.
10. Explain whether cost columns are calculated from `Time`; they will remain excluded from ML even
    if requalification succeeds.

If these items are authoritatively resolved, the 11,033-row file could be reconsidered for a
restricted order–department duration task, with all operations from an order kept in one temporal
partition. Without them, creating a cleaned training table would manufacture semantics rather than
clean data.

## Reproduction

Download the exact current source and capture its metadata:

```powershell
$base = 'data\external\production_timing_kaggle\v14\original'
New-Item -ItemType Directory -Path $base -Force
Invoke-WebRequest `
  -Uri 'https://www.kaggle.com/api/v1/datasets/download/engamohammed/production-timing' `
  -OutFile "$base\production-timing-v14.zip"
Invoke-WebRequest `
  -Uri 'https://www.kaggle.com/api/v1/datasets/view/engamohammed/production-timing' `
  -OutFile "$base\kaggle-metadata-v14.json"
Get-FileHash "$base\production-timing-v14.zip" -Algorithm SHA256
```

Reproduce the read-only profile:

```powershell
.\.venv\Scripts\python.exe scripts\audit_production_timing.py `
  --archive data\external\production_timing_kaggle\v14\original\production-timing-v14.zip `
  --output data\external\production_timing_kaggle\v14\qualification_profile.json
```

The script reads the original ZIP, validates its expected members, and writes descriptive audit
statistics. It contains no estimator, fitting step, preprocessing output, or artifact authorization
change.

## Phase boundary

No model training, feature preprocessing, model comparison, uncertainty calibration, dataset
cleaning, runtime integration, frontend change, optimizer change, or Phase 5 policy change was
performed. The old eight-row simulated artifact remains `SIMULATED_DEMO / NOT AUTHORIZED`.

Candidate A does not open the training gate. Phase 6A should continue with another candidate or
authoritative clarification of this source.
