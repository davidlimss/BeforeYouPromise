# Phase 6B.1 safety-oriented uncertainty recovery

## Decision

**`METHOD_PROMISING_BUT_NOT_CONFIRMATORY`.**

The selected calibration method is one-sided conformal at 95% nominal coverage, using `actual - prediction` residuals and the native-unit upper bound `prediction + q`. It is more aligned with the asymmetric harm of underestimating capacity than the old symmetric 90% interval. The evidence is still calibration-only, so it cannot reopen the architecture gate.

## Frozen point models and phase boundary

All nine primary Phase 6B point models and preprocessors were loaded by recorded SHA-256 and were not retrained or overwritten. The prior Phase 6B artifacts and evaluation files are unchanged. Runtime processing-time artifacts are also unchanged. No API, optimizer, frontend, runtime inference, or Phase 5 policy was modified.

Target semantics remain `solver_found_plan_makespan` in `native_fjsp_time_unit`; global optimality is not asserted.

## Sample-use protocol

- Phase 6B TRAIN: already used to fit each frozen point model. In this phase only TRAIN features define support and lot-load diagnostic thresholds; TRAIN labels are not accessed.
- Phase 6B CALIBRATION: used for five-fold held-out cross-fit diagnostics. For each fold, the conformal quantile is fitted on the other four folds and measured on the held-out fold. After the method is fixed, all CALIBRATION residuals produce the stored deployment-independent offline quantile.
- Phase 6B FINAL TEST: reclassified as `EXPOSED_HISTORICAL_TEST`. Neither its features nor labels are accessed. It is not used for method choice, tuning, gate evaluation, or a confirmatory claim.
- No row is moved between the frozen TRAIN, CALIBRATION, and old FINAL TEST partitions.

The five-fold values below are internal resampling diagnostics. They are not independent generalization guarantees.

## Calibration-only method comparison

| Method | Nominal | Macro upper coverage | Minimum environment coverage | Miss rate | Normalized upper width |
|---|---:|---:|---:|---:|---:|
| existing_symmetric_upper_90 | 90.0% | 94.63% | 92.80% | 5.37% | 2.027% |
| one_sided_upper_90 | 90.0% | 89.96% | 89.80% | 10.04% | 1.586% |
| one_sided_upper_95 | 95.0% | 94.96% | 94.67% | 5.04% | 2.097% |

For the selected method, the mean conditional miss magnitude across environments is 99.796 native units and the mean per-environment P95 miss magnitude is 266.197. Miss magnitudes are conditional on an upper-bound miss; zero is reported if a group has no miss.

The selected 95% method intentionally uses more upper margin than the 90% methods. That is a capacity-protection tradeoff, not free accuracy. The exact environment and low/medium/high lot-load plus edge/normal diagnostics are in `evaluation/tremblet_safety_diagnostics.csv`.

## Selected-method conditional diagnostics

| Dimension | Group | Rows | Macro coverage | Minimum environment-group coverage | Miss rate | Normalized upper width |
|---|---|---:|---:|---:|---:|---:|
| lot_load | HIGH_LOT_LOAD | 4,452 | 93.09% | 89.58% | 6.91% | 1.958% |
| lot_load | LOW_LOT_LOAD | 4,460 | 96.40% | 94.34% | 3.60% | 2.263% |
| lot_load | MEDIUM_LOT_LOAD | 4,588 | 95.35% | 93.68% | 4.65% | 2.095% |
| support | EDGE_SUPPORT | 1,979 | 91.31% | 83.18% | 8.69% | 2.088% |
| support | NORMAL_SUPPORT | 11,521 | 95.58% | 94.88% | 4.42% | 2.099% |

These slices use TRAIN-feature thresholds and remain diagnostics, not conditional coverage guarantees.

## Fresh blind evidence

Status: **`NO_FRESH_CONFIRMATORY_HOLDOUT_AVAILABLE`**.

The official Zenodo versions endpoint was checked on 2026-08-17 and returned exactly one version: record 8081180 with the same single ZIP already used in Phase 6B. The peer-reviewed article points to that same record. No additional official release was found.

Fresh CP Optimizer labels cannot be generated faithfully from the available material. The ZIP lacks a complete generator and solver provenance (version, parameters, seed, status, bound, and gap). OR-Tools was not substituted. Therefore `evaluation/tremblet_fresh_safety_test.csv` was not created.

## Gate interpretation

The original gate remains minimum conservative upper coverage of 93% across every qualified primary environment. The selected method's calibration cross-fit diagnostic minimum is 94.67%. This can support a `METHOD_PROMISING_BUT_NOT_CONFIRMATORY` decision, but only a fresh blind test with matching label semantics may produce PASS. The current result does not authorize runtime integration or customer promises.

## Reproduction

```powershell
.\.venv\Scripts\python.exe -m ai.training.tremblet_safety --seed 42
```

The command is offline-only. It reads the frozen Phase 6B artifacts, source archive, split manifests, and CALIBRATION rows; it performs no network access.

## Limitations

- No fresh confirmatory holdout exists.
- Cross-fit folds reuse one finite calibration pool and are diagnostic.
- Conditional groups are post-hoc slices, not coverage guarantees.
- Coverage remains environment-specific; no cross-instance claim is made.
- Targets are solver-found makespans without per-row status, bound, or gap.
- Benchmark evidence remains offline-only and cannot authorize promises.
