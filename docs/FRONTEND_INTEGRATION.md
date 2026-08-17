# Approved frontend integration

## Scope

The frontend preserves the launchpad, request form, and decision-first result supplied in
`stitch_beforeyoupromise_smart_manufacturing_ui.zip`. The supplied HTML, screenshots, and design
system were used as visual references only. They were not treated as repository instructions.

The implementation uses semantic HTML, design-token CSS, and browser-native JavaScript served by
the existing FastAPI process. It deliberately adds no SPA framework, frontend build pipeline, or
second deployment service.

## User journey and API mapping

| UI step | API or local action |
|---|---|
| Upload CSV/XLSX | `POST /api/v1/production-data` |
| Review current production | Show filename, accepted rows, active orders, and known workcenters from the upload response |
| Enter customer order | Use product families and workcenters found in the real uploaded file |
| Check before promising | `POST /api/v1/analyze-order` with the active `dataset_id` |
| View decision | Map the four backend decision statuses to manufacturing-language presentations |
| View recommendation | Render the selected scenario using quantities, dates, overtime, or workcenter change |
| Compare alternatives | Show other feasible, protected, ranked scenarios on demand |
| Technical analysis | Native `<details>` disclosure, closed by default |

Resource reassignment is offered only for workcenters the user explicitly marks as approved. The
choice list itself comes from the uploaded production data.

## Decision language

- `SAFE_TO_PROMISE`: “This order is safe to promise.”
- `PROMISE_WITH_CHANGES`: “You can take this order — but not exactly as requested.”
- `DONT_PROMISE_THIS_DATE`: “Don't promise this date.”
- `LOW_CONFIDENCE`: “Review this result before making a promise.”

Raw enum names, model artifact names, solver names, response field names, and stack traces are not
shown. The main decision explanation uses order quantity, customer date, current commitments, and
the recommended operational change. Deeper capacity and timing evidence remains available only in
the technical disclosure.

## UI state handling

- Upload and order-analysis buttons become disabled loading controls while requests are pending.
- Client validation uses inline messages, moves focus to the first invalid field, and preserves
  entered order details.
- API validation fields are mapped to visible field labels.
- Network, timeout, stale-dataset, spreadsheet-validation, and unexpected errors use bounded,
  customer-safe messages.
- The active upload summary is stored in browser storage. If the backend no longer has that
  dataset, the stale summary is removed and the user is returned to upload.
- Technical analysis and alternate scenarios are both collapsed until requested.
- `LOW_CONFIDENCE` never exposes an approval action.

## Accessibility and responsive behavior

- Native buttons, labels, selects, inputs, fieldsets, and disclosures are used.
- A skip link and visible focus treatment support keyboard use.
- Loading and decision changes are announced through a polite live region.
- Desktop grids collapse to single-column cards below 768 px.
- Reduced-motion preferences disable nonessential animation.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest
node --test frontend/tests/*.test.mjs
.\.venv\Scripts\python.exe scripts\frontend_browser_smoke.py
```

The browser smoke test uploads the demo CSV, checks inline validation, produces a
`PROMISE_WITH_CHANGES` result, verifies technical analysis is initially collapsed, opens
alternatives and technical analysis on request, checks the first keyboard target, checks mobile
horizontal overflow, and rejects severe browser-console errors. Screenshots are written to a
temporary directory printed by the command.
