# Sales System Analysis Roadmap

## Milestone 1 — Reliable CSV processing

The CSV command validates records, reports every field error on a rejected row,
and calculates per-sale, per-product, and total revenue with Decimal. It
preserves source data, reports batch counts on standard error, and distinguishes
row validation errors from file-level input errors. The uv lockfile and bundled
CSV fixture make setup and tests reproducible.

## Milestone 2 — Export and reconcile batches

Add an optional rejected-record CSV export with record numbers and error
messages. Add a machine-readable revenue report so batch results can be
reconciled without parsing terminal output. Keep input files read-only and
define the export format and rounding policy before implementation.

## Later milestones

Evaluate streaming and memory use against representative large CSV files.
Consider persistent storage, an API, or a dashboard once there is a concrete
need for historical or interactive reporting.
