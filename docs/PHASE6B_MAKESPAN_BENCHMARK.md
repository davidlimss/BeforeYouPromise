# Phase 6B offline makespan benchmark

## Decision

**DO_NOT_PROCEED**

This decision is limited to designing/reviewing a separate plan-level capacity architecture. Every artifact remains `OFFLINE_BENCHMARK_ONLY`; no runtime promise authorization is granted.

## Experimental contract

The experiment estimates `solver_found_plan_makespan` in `native_fjsp_time_unit` for new lot-size vectors within a known fixed FJSP environment. It does not estimate job processing hours, factory lead time, or a globally proven optimum.

Each environment is modeled independently. The deterministic split is 70% TRAIN, 15% CALIBRATION, and 15% untouched FINAL TEST. Candidate and hyperparameter selection uses 3-fold CV only inside TRAIN. Split-conformal residuals use only CALIBRATION. FINAL TEST is evaluated once after both choices are frozen.

The bounded candidate grid contains train mean, train median, Ridge, Random Forest, Extra Trees, and Histogram Gradient Boosting. XGBoost was installed but excluded: the required scikit-learn ensembles already cover nonlinear tabular models, and another framework was not justified for this bounded competition experiment.

## Primary results — nine setup-enabled Hurink environments

| Environment | Best model | MAE | RMSE | NMAE | NRMSE | R² | 90% coverage | Norm. width | Median ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `setup_mt6_lot_1_5` | hist_gradient_boosting | 2.493 | 3.167 | 0.585% | 0.744% | 0.98730 | 88.67% | 2.346% | 7.6038 |
| `setup_mt6_lot_5_20` | hist_gradient_boosting | 9.513 | 12.014 | 1.011% | 1.276% | 0.98524 | 89.40% | 4.088% | 7.1787 |
| `setup_mt6_lot_10_40` | hist_gradient_boosting | 17.768 | 22.447 | 1.075% | 1.358% | 0.98809 | 91.40% | 4.753% | 7.1730 |
| `setup_mt10_lot_1_5` | ridge | 32.828 | 42.983 | 0.437% | 0.572% | 0.98472 | 88.87% | 1.748% | 1.4238 |
| `setup_mt10_lot_5_20` | ridge | 158.275 | 202.312 | 0.974% | 1.245% | 0.97258 | 88.07% | 3.914% | 1.3491 |
| `setup_mt10_lot_10_40` | hist_gradient_boosting | 289.981 | 365.402 | 1.041% | 1.312% | 0.97597 | 90.27% | 4.157% | 7.1718 |
| `setup_mt20_lot_1_5` | ridge | 164.684 | 205.688 | 1.423% | 1.777% | 0.68975 | 88.74% | 5.693% | 1.2968 |
| `setup_mt20_lot_5_20` | ridge | 284.026 | 354.485 | 1.255% | 1.566% | 0.90497 | 90.07% | 5.107% | 1.2076 |
| `setup_mt20_lot_10_40` | ridge | 450.313 | 563.190 | 1.222% | 1.529% | 0.93964 | 87.48% | 4.625% | 1.6900 |

| Aggregate | NMAE | NRMSE | R² | 90% coverage | Conservative coverage | Norm. width | Under-rate | Norm. under magnitude | Median ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Macro mean | 1.003% | 1.264% | 0.93647 | 89.22% | 94.10% | 4.048% | 49.82% | 1.027% | 4.0105 |
| Macro median | 1.041% | 1.312% | 0.97597 | 88.87% | 94.40% | 4.157% | 50.13% | 1.048% | 1.6900 |

Selected-family frequency: `ridge` in 5/9 environments; full counts are `{'hist_gradient_boosting': 4, 'ridge': 5}`.

### Cross-environment validation consistency

| Model family | Validation NMAE mean | Median | Std. dev. | Worst environment | Selected environments |
|---|---:|---:|---:|---:|---:|
| `hist_gradient_boosting` | 1.175% | 1.154% | 0.372% | 1.714% | 4 |
| `ridge` | 1.327% | 1.272% | 0.527% | 2.469% | 5 |
| `extra_trees` | 1.740% | 1.762% | 0.556% | 2.694% | 0 |
| `random_forest` | 1.923% | 1.851% | 0.521% | 2.794% | 0 |
| `train_median` | 5.841% | 5.096% | 2.314% | 10.290% | 0 |
| `train_mean` | 5.842% | 5.096% | 2.315% | 10.289% | 0 |

By the predeclared consistency definition (lowest macro mean TRAIN-only validation NMAE), `hist_gradient_boosting` is the most consistent non-baseline family at 1.175% mean and 0.372% standard deviation. `ridge` still won the per-environment selection policy most often (5/9); these are distinct statements.

## Baseline comparison

Macro NMAE of selected models was 1.003%, versus 5.786% for the better of train mean/median in each environment. Relative reduction: 82.67%.

## Uncertainty and safety-oriented error

Macro empirical coverage of the nominal 90% interval was 89.22%. Macro conservative upper-bound coverage was 94.10%, with normalized interval width 4.048%.

Point predictions under-estimated the solver-found target in 49.82% of primary test rows. The environment-macro normalized mean magnitude among under-predicted rows was 1.027% of that environment's mean target. This is why future safety analysis must consume the upper interval rather than the point estimate. Conservative coverage is not an end-to-end business false-safe rate.

Raw native-unit magnitudes are meaningful only within their own environment:

| Environment | Under-rate | Mean under | Norm. mean under | Abs. error p95 | Max abs. error | Corr(error,target) | Corr(error,load) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `setup_mt6_lot_1_5` | 51.00% | 2.476 | 0.581% | 6.326 | 11.949 | -0.0623 | -0.0707 |
| `setup_mt6_lot_5_20` | 50.33% | 9.366 | 0.995% | 23.966 | 47.806 | 0.0201 | 0.0005 |
| `setup_mt6_lot_10_40` | 50.13% | 17.511 | 1.060% | 45.180 | 75.054 | -0.0390 | -0.0074 |
| `setup_mt10_lot_1_5` | 53.76% | 32.594 | 0.434% | 83.529 | 441.992 | -0.0490 | -0.0684 |
| `setup_mt10_lot_5_20` | 45.70% | 170.306 | 1.048% | 395.603 | 931.634 | -0.0462 | -0.0895 |
| `setup_mt10_lot_10_40` | 52.90% | 286.078 | 1.027% | 711.370 | 1273.894 | -0.0386 | -0.0455 |
| `setup_mt20_lot_1_5` | 48.77% | 167.742 | 1.449% | 394.480 | 873.600 | 0.0776 | 0.0128 |
| `setup_mt20_lot_5_20` | 48.63% | 299.763 | 1.325% | 684.446 | 1157.754 | 0.0833 | 0.0285 |
| `setup_mt20_lot_10_40` | 47.10% | 487.387 | 1.323% | 1063.081 | 2101.059 | 0.1587 | 0.0892 |

## Support-edge analysis

`EDGE_SUPPORT` means at least one feature lies outside the TRAIN min/max, RMS feature-z distance exceeds the TRAIN 95th percentile, or total lot load lies outside the TRAIN 5th/95th percentiles. It is a pragmatic support flag, not statistical confidence.

The mean EDGE minus NORMAL NMAE difference across environments with sufficient samples was 0.189 percentage points.

Per-row predictions, largest-error ranks, under/over direction, lot load, support flags, and 90% bounds are in `evaluation/tremblet_error_analysis.csv`.

## Inference latency

Primary macro-median single-row inference latency was 1.6900 ms; macro mean p95 was 6.6820 ms on the recorded evaluation machine. This measures ML preprocessing plus prediction only. No speedup claim against CP Optimizer is made because equivalent solver runs were not timed locally.

## Supplementary robustness results

The thirteen setupless files remain separate from the headline benchmark.

| Environment | Best model | MAE | RMSE | NMAE | NRMSE | R² | 90% coverage | Norm. width | Median ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `setupless_mk1_lot_1_5` | hist_gradient_boosting | 1.959 | 2.471 | 1.562% | 1.970% | 0.97910 | 89.27% | 6.327% | 7.5050 |
| `setupless_mk2_lot_1_5` | hist_gradient_boosting | 1.210 | 1.519 | 1.400% | 1.758% | 0.97816 | 91.61% | 6.033% | 7.8145 |
| `setupless_mk3_lot_1_5` | ridge | 0.790 | 0.990 | 0.128% | 0.161% | 0.99980 | 90.61% | 0.533% | 1.2265 |
| `setupless_mk4_lot_1_5` | ridge | 3.012 | 3.817 | 1.554% | 1.969% | 0.96495 | 90.94% | 6.326% | 1.2682 |
| `setupless_mk5_lot_1_5` | ridge | 1.938 | 2.431 | 0.365% | 0.458% | 0.99782 | 87.48% | 1.409% | 1.3657 |
| `setupless_mk6_lot_1_5` | hist_gradient_boosting | 2.480 | 3.173 | 1.273% | 1.628% | 0.97434 | 89.74% | 5.230% | 7.4310 |
| `setupless_mk7_lot_1_5` | ridge | 6.589 | 9.068 | 1.514% | 2.083% | 0.94683 | 89.67% | 5.575% | 1.4480 |
| `setupless_mk8_lot_1_5` | ridge | 14.147 | 20.389 | 0.885% | 1.275% | 0.98079 | 91.87% | 3.203% | 1.4700 |
| `setupless_mk9_lot_1_5` | ridge | 5.463 | 8.017 | 0.583% | 0.856% | 0.99403 | 88.74% | 2.093% | 1.4163 |
| `setupless_mk10_lot_1_5` | ridge | 7.795 | 10.219 | 1.243% | 1.630% | 0.95854 | 89.41% | 5.089% | 1.5036 |
| `setupless_mt6_lot_1_5` | hist_gradient_boosting | 2.006 | 2.721 | 1.101% | 1.493% | 0.99174 | 90.67% | 5.159% | 5.3587 |
| `setupless_mt10_lot_1_5` | hist_gradient_boosting | 35.881 | 46.118 | 1.217% | 1.565% | 0.97816 | 90.47% | 5.102% | 7.2156 |
| `setupless_mt20_lot_1_5` | ridge | 38.883 | 49.344 | 1.168% | 1.483% | 0.97276 | 89.07% | 4.458% | 1.3326 |

| Aggregate | NMAE | NRMSE | R² | 90% coverage | Conservative coverage | Norm. width | Under-rate | Norm. under magnitude | Median ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Macro mean | 1.076% | 1.410% | 0.97823 | 89.97% | 93.53% | 4.349% | 46.45% | 1.172% | 3.5658 |
| Macro median | 1.217% | 1.565% | 0.97816 | 89.74% | 93.67% | 5.102% | 46.50% | 1.297% | 1.4700 |

## Validation-level stability

For every primary environment, the selected configuration was re-evaluated with three deterministic 3-fold seeds using TRAIN only. These results are in each environment's `metadata.json`; neither CALIBRATION nor FINAL TEST was exposed.

## Predeclared architecture-adaptation evidence checks

- PASS — `macro_nmae_at_most_5_percent`
- PASS — `every_environment_nmae_at_most_10_percent`
- PASS — `macro_relative_nmae_improvement_over_best_simple_baseline_at_least_20_percent`
- PASS — `macro_90_interval_coverage_between_88_and_92_percent`
- FAIL — `minimum_conservative_coverage_at_least_93_percent`
- PASS — `every_environment_p95_inference_below_100_ms`

## Answers required by Phase 6B

1. **Does ML materially beat mean/median?** Yes; macro normalized-error reduction was 82.67%.
2. **Most consistent family:** `hist_gradient_boosting` by macro TRAIN-only validation NMAE (1.175% mean, 0.372% standard deviation). `ridge` was selected most often (5/9).
3. **Primary error:** macro NMAE 1.003% and macro NRMSE 1.264%; per-environment values remain the authoritative view.
4. **Conformal coverage:** macro empirical 90% coverage was 89.22%.
5. **Under-prediction:** point under-rate was 49.82%; 90% upper-bound coverage was 94.10%.
6. **Interactive latency:** all-environment p95-below-100-ms gate was met; this does not compare against solver runtime.
7. **Architecture decision:** `DO_NOT_PROCEED` within the stated scope.

## Artifacts and reproducibility

Each `artifacts/benchmarks/tremblet/<environment_id>/` directory contains `model.joblib`, `preprocessing.joblib`, `conformal.json`, and `metadata.json`. Exact split indices and stable feature-derived sample IDs are under `evaluation/splits/`.

```powershell
.\.venv\Scripts\python.exe -m ai.training.tremblet_benchmark --seed 42
```

Deterministic seeds reproduce splits and model calculations where supported. Wall-clock training/inference timing and timestamps naturally vary by machine and run.

## Supported claim

“Machine-learning models were evaluated for plan-level solver-found makespan estimation within known Flexible Job Shop benchmark environments using separate training, calibration, and untouched test samples, with empirical split-conformal uncertainty evaluation.”

## Forbidden claims and stop boundary

This benchmark does not establish actual factory processing time, hours, unseen-factory generalization, Indonesian SME validation, global label optimality, production readiness, or automatic promise safety. No API, frontend, Phase 5, CP-SAT constraint, decision state, runtime artifact, or authorization was changed.
