# Canonical operational schema

Dates are calendar dates. Processing time is remaining work in production hours. The
scheduler converts hours into integer production-hour slots conservatively by rounding up.

| Field | Required to ingest | Type | Rule |
|---|---:|---|---|
| `order_id` | yes | text | non-empty and unique |
| `product_family` | yes | text | non-empty |
| `quantity` | yes | number | greater than zero |
| `due_date` | yes | date | parseable; not before `release_date` |
| `workcenter` | yes | text | one fixed eligible workcenter in milestone 1 |
| `status` | yes | enum | active, queued, released, pending, completed, cancelled |
| `processing_time` | no | hours | greater than zero when present |
| `release_date` | no | date | defaults to the planning date for scheduling |
| `setup_family` | no | text | retained; setup transitions are not modeled yet |
| `priority` | no | integer | positive; defaults to 1 |

The mapping layer accepts canonical English headings and common variants, including
`Jumlah` → `quantity`, `Tanggal Selesai` → `due_date`, and `Mesin` → `workcenter`.
An optional JSON mapping may be supplied when a company uses other names.

## Status semantics

- `active`, `queued`, `released`, and `pending` are scheduled as remaining commitments.
- `completed` rows are excluded from current capacity and may train the baseline.
- `cancelled` rows are excluded from both current capacity and baseline training.
