# Generality and demo-assumption audit

## Scope and search

The repository was searched with this case-insensitive expression:

```text
demo|sample|mock|hardcod|fixture|ORD-|product A|350|150|500|Friday|predefined|expected_result
```

Every match is classified below. Matches are grouped by file and purpose so repeated CSS values,
fixture rows, and documentation references have one unambiguous classification.

| Classification | Complete match groups | Disposition |
|---|---|---|
| `RUNTIME_LOGIC` | Former request/UI `processing_time` override; former `SIMULATED_DEMO` status branch and demo-specific inference warnings; former first-feasible-only partial-split loop; demo-specific leakage text in `ai/features/processing_time.py` | Removed or generalized. Runtime duration now always comes from actual model inference and the interval upper bound. Authorization comes from artifact policy. Every configured partial split is solved. Leakage output describes the supplied training frame. |
| `TEST_FIXTURE` | `tests/conftest.py`; all `tests/test_*.py` matches including `ORD-*`, quantities, and `data/demo` paths; all `frontend/tests/*.test.mjs` matches including the 350/150 rendering fixture; `scripts/frontend_browser_smoke.py` sample inputs and `expected_results` | Retained. These values define reproducible inputs or presentation assertions and invoke the real inference, solver, ranking, and serialization code. The smoke test now uses an isolated, explicitly authorized test copy of the real artifacts; it no longer supplies a duration. |
| `SAMPLE_DATA` | Every match under `data/demo/`; numeric records in its CSV files; default sample dataset paths in `ai/training/run.py` and `ai/training/uncertainty_run.py`; persisted artifact records under `ai/artifacts/processing_time_v1/` | Retained as labelled sample input and reproducibility evidence. No runtime branch checks the path, order IDs, categories, quantities, or classification value. The bundled artifact remains fail-closed through generic authorization metadata. |
| `UI_PLACEHOLDER` | Numeric CSS/UI constants in `frontend/styles.css`; the five-second toast timer in `frontend/js/app.js`; HTTP status comparisons in `frontend/js/api.js` and `backend/app/main.py`; Google Fonts weights in `frontend/index.html` | Retained. These lexical matches are presentation timing/style or HTTP protocol values, not manufacturing outcomes. There are no production-data placeholders in runtime decision code. |
| `DOCUMENTATION` | All matches in `README.md`, `docs/*.md`, `data/demo/README.md`, and persisted JSON explanations | Retained where they accurately label sample evidence and limitations; stale claims about manual duration overrides and model disconnection were corrected. Persisted JSON is regenerated from generic training code and records the sample dataset provenance. |

## Demo-specific behavior found and corrected

1. An optional incoming `processing_time` could bypass ML inference. The UI field and API schema
   field were removed, extra fields are rejected, and the orchestration service has no supplied-
   duration branch.
2. Automatic-commitment safety depended on a literal `SIMULATED_DEMO` classification. It now
   depends only on explicit `decision_policy` metadata in both model and calibration artifacts;
   missing authorization fails closed.
3. Inference warnings and training leakage notes embedded demo-specific prose. They now report
   artifact policy and facts calculated from the supplied training frame.
4. Partial-delivery generation stopped after the first feasible configured fraction. It now
   predicts both lots and solves every configured fraction before ranking actual results.
5. Final decision semantics lived in backend orchestration. Generic requested/alternative status
   resolution and headings now live in `decision/policy.py`; domain contracts live in
   `decision/contracts.py`; the decision package has no backend dependency.
6. The browser smoke test supplied manual processing hours. It now drives the same ML and CP-SAT
   path as an ordinary browser request.

## Legitimate retained material

- `data/demo/` is sample input only and remains clearly labelled simulated.
- Deterministic tests retain concrete order IDs, products, dates, quantities, capacities, and a
  350/150 presentation fixture. They define input conditions and expected properties; they do not
  replace the model, optimizer, scenario generator, or complete API response.
- The CLI defaults point to the bundled sample history for developer convenience. Callers can pass
  any valid canonical CSV/XLSX path, and no transformation or decision branch recognizes that
  default path.
- CSS numbers, HTTP 500 handling, timeouts, and font weights are unrelated lexical matches.

## Evidence of data-driven behavior

- API tests prove a manual-duration field is rejected.
- Safe, later-date, partial-delivery, overtime, and low-confidence cases use different requests and
  all traverse the same endpoint.
- Solver properties prove reducing capacity cannot improve infeasibility and adding a commitment
  cannot create capacity.
- Inference properties prove a larger quantity triggers a new, larger prediction and strongly OOD
  input becomes low confidence.
- Scenario tests prove all configured partial fractions are evaluated and that each partial and
  remainder quantity has its own model prediction.
- Each response carries a decision trace with dataset version, model version, prediction inputs,
  uncertainty bounds, confidence, every generated scenario, solver status/runtime, ranks, and the
  final decision.

### Required unrelated cases

| Case | Different input condition | Computed result | Test |
|---|---|---|---|
| A | 500 units due 2026-08-21 on M1 | Exact request is safe | `test_upload_and_safe_analyze_order` |
| B | 500 units due 2026-08-18, overtime disabled, 90% split only | Later full-delivery date wins | `test_later_deadline_is_selected_when_other_levers_are_not_feasible` |
| C | 500 units due 2026-08-18 with a 50% split candidate and configured split cost | Partial delivery outranks later full delivery | `test_partial_delivery_outranks_a_later_full_delivery_by_customer_closeness` |
| D | 400 units due 2026-08-18 with up to two overtime hours per weekday | Overtime preserves full on-time quantity and wins | `test_overtime_is_preferred_when_it_preserves_the_full_requested_delivery` |
| E | Product/workcenter combination absent from comparable history | Feasible schedule remains `LOW_CONFIDENCE` | `test_low_confidence_ml_duration_blocks_automatic_promise` |

The concrete values are test inputs only. No runtime module recognizes these cases, IDs, dates,
products, workcenters, or expected decisions.

## Updated runtime flow

```text
CSV/XLSX bytes
  -> generic ingestion and optional column mapping
  -> canonical validation
  -> immutable production state from uploaded rows
  -> incoming request validation
  -> feature generation per eligible workcenter
  -> persisted model prediction
  -> uncertainty interval and OOD/comparability guardrails
  -> ceil(interval upper bound) duration
  -> protected existing-commitment baseline solve
  -> exact requested-scenario CP-SAT solve
       -> safe + authorized: SAFE_TO_PROMISE
       -> feasible + untrusted evidence: LOW_CONFIDENCE
       -> unsafe: generate configured alternatives
            -> recompute predictions for changed quantities/resources
            -> solve every generated candidate
            -> discard infeasible/unprotected candidates from ranking
            -> rank factual results by customer service, tardiness, overtime, cost, tie-break
                 -> authorized best: PROMISE_WITH_CHANGES
                 -> untrusted best: LOW_CONFIDENCE
                 -> no feasible best: DONT_PROMISE_THIS_DATE
  -> factual explanation + complete decision trace
```
