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
| `processing_time` | conditional | remaining hours | required and positive for every current job |
| `release_date` | no | date | defaults to the planning date for scheduling |
| `setup_family` | no | text | retained; setup transitions are not modeled yet |
| `priority` | no | integer | positive; defaults to 1 |

The mapping layer accepts canonical English headings and common variants, including
`Jumlah` → `quantity`, `Tanggal Selesai` → `due_date`, and `Mesin` → `workcenter`.
An optional JSON mapping may be supplied when a company uses other names.

## Status semantics

- `active`, `queued`, `released`, and `pending` are scheduled as remaining commitments.
- `completed` and `cancelled` rows are excluded from current capacity.

Phase 1 never predicts missing processing time. A current job without remaining processing
hours is rejected with `MISSING_ACTIVE_PROCESSING_TIME`.
