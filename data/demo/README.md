# Simulated demo data

`production_jobs.csv` is a small, deterministic current-production scenario created
only to exercise ingestion, validation, production-state construction, and scheduling.
It contains no ML training history.

`historical_processing_times.csv` restores the eight completed, canonical demo records
that existed before Phase 1 separated current state from historical data. They are used
only to verify the Phase 2 training pipeline. Neither file is an industrial observation,
and the eight-row sample cannot support production performance claims.

The planning date is 2026-08-17. Workcenters use the MVP calendar of eight
production hours per weekday.
