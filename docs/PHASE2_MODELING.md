# Phase 2 processing-time model comparison

## Evidence boundary

The only available historical target data is
`data/demo/historical_processing_times.csv`: eight simulated completed jobs restored unchanged
from the repository's earlier canonical demo. Results validate the pipeline, not industrial
accuracy. The active-job file is never used for training.

## Leakage analysis

Target: `processing_time` in production hours.

Selected features available before production starts:

- numeric: `quantity`;
- categorical: `product_family`, `workcenter`.

Excluded fields:

| Field | Reason |
|---|---|
| `order_id` | identifier and memorization risk |
| `processing_time` | direct target leakage |
| `release_date` | temporal split key; excluded from features |
| `due_date` | commercial/planning decision rather than intrinsic duration |
| `status` | training eligibility and constant (`completed`) |
| `setup_family` | exact duplicate of `product_family` in this demo |
| `priority` | constant in this demo |

The automated leakage report is persisted before training. Training aborts if a future-outcome
column is detected or the target appears in selected features.

## Split strategy

Rows are ordered by `release_date`, then `due_date`, then `order_id`. Whole release-date groups
are kept together. The target is a 25% chronological holdout with at least four training and two
holdout rows.

For the current demo:

- training: six jobs released through 2026-07-22;
- holdout: two jobs released on 2026-07-29.

No shuffling or random split is used. The holdout is used to compare candidates, which means
there is no untouched final test set—an explicit weakness caused by the eight-row sample.

## Preprocessing

- numeric missing values: training median;
- numeric scaling: `StandardScaler`;
- categorical encoding: dense one-hot with unknown categories ignored;
- all preprocessing is fitted on training rows during comparison;
- after selection, preprocessing and the selected estimator are refit on all eight rows.

The fitted preprocessing artifact is persisted separately from the estimator, plus a complete
inference pipeline for convenience.

## Candidates and selection

All required candidates are declared before evaluation:

- global mean;
- global median;
- linear regression;
- Ridge (`alpha=1.0`);
- random forest (200 trees, fixed seed, one worker);
- histogram gradient boosting (fixed seed).

Selection occurs only after every candidate finishes: lowest holdout MAE, then RMSE, then a
documented simplicity order for exact ties. XGBoost is installed locally but is not justified
for eight rows. CatBoost is absent and similarly unjustified.

## Persisted artifacts

`ai/artifacts/processing_time_v1/` contains:

- `model_comparison.csv`;
- `best_model.joblib`;
- `preprocessing.joblib`;
- `inference_pipeline.joblib`;
- `feature_schema.json`;
- `leakage_analysis.json`;
- `reproducibility_metadata.json`.

No artifact is integrated with FastAPI or the frontend in Phase 2.
