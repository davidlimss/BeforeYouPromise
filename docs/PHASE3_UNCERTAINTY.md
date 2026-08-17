# Phase 3 uncertainty-aware inference

## Scope and evidence boundary

Phase 3 wraps the Phase 2 linear-regression artifact with an offline prediction interval and
explicit confidence guardrails. It does not connect the model to FastAPI, the scheduler, or a
frontend.

The calibration data remains the same eight simulated completed jobs. The output is suitable for
validating the inference contract, not for unattended production decisions.

## Interval method

Each historical row is held out once. A fresh copy of the selected Phase 2 estimator and
preprocessing pipeline is fitted on the other seven rows, then the absolute prediction residual
for the held-out row is recorded. The finite-sample residual quantile becomes the symmetric
interval radius around the Phase 2 point prediction. Lower bounds are clipped at zero production
hours.

The nominal coverage is 80%. With eight calibration scores, 80% uses rank
`ceil((8 + 1) * 0.80) = 8`. A 90% finite interval is not supportable with eight scores because its
required rank would be nine. The implementation rejects configurations whose requested coverage
cannot be represented by the available finite scores.

This is an empirical leave-one-out residual interval. Formal marginal coverage is not claimed:
the same small demo history influenced Phase 2 model selection, and the sample is too small to
establish exchangeability, stable conditional coverage, or industrial generalization.

When at least four exact product-family/workcenter comparables exist, their residual radius is
used. Otherwise inference uses the global radius and triggers the insufficient-comparables
guardrail.

## Guardrails and confidence

Every response exposes the point prediction, lower and upper bounds, nominal coverage, confidence
label, triggered guardrails, warnings, and fallback decision.

`LOW` confidence is mandatory when any of these conditions holds:

- a categorical value was absent from calibration history;
- quantity is outside the comparable group's three-IQR outer fences;
- fewer than four rows have the exact product-family/workcenter combination;
- interval width exceeds 50% of the absolute point prediction;
- the raw point prediction is non-positive.

Quantity outside the observed min/max but inside the strong-OOD fence remains visible as a warning.
It does not by itself trigger the stronger OOD fallback.

The low-confidence fallback does not hide the model output. It requires manual review and returns
the interval upper bound as a conservative processing-time value. Because the current calibration
is simulated and contains fewer than 30 rows, an otherwise clean response is labelled `MEDIUM`,
never `HIGH`.

## Reproducibility

`uncertainty_calibration.json` contains:

- all eight LOO predictions and absolute residuals;
- global and comparable-group interval radii;
- known categorical levels;
- global and group-specific numeric reference distributions and OOD fences;
- every confidence-policy threshold;
- dataset and Phase 2 metadata hashes;
- source commit and working-tree state;
- limitations and the explicit coverage statement.

Calibrate after the Phase 2 artifacts exist:

```powershell
.\.venv\Scripts\python.exe -m ai.training.uncertainty_run
```

Run an uncertainty-aware offline prediction:

```powershell
.\.venv\Scripts\python.exe -m ai.inference.run --quantity 480 --product-family A --workcenter M1
```

No uncertainty result is produced if the calibration artifact is missing or refers to a different
dataset or selected estimator.
