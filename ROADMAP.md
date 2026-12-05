# Sales System Analysis Roadmap

## Milestone 1 — Reliable CSV processing (complete)

The CSV command validates records, reports field errors, and calculates
per-sale, per-product, and total revenue with Decimal. It preserves source
files and distinguishes invalid records from file-level errors.

## Milestone 2 — Data persistence and batch reconciliation (complete)

PostgreSQL stores each sale once by ID and tracks import attempts with source
digests, status, counts, and inserted revenue. The import command distinguishes
duplicates from conflicts and produces a rejected CSV and JSON reconciliation
report. The historical CLI provides totals, product revenue, date-range queries,
and import history. Docker Compose, Alembic, and PostgreSQL integration tests
cover local setup and verification.

## Next milestone — Large-batch performance and operational recovery

Measure memory and throughput with representative CSVs. Use the results to
decide whether to stream validation and use staged database writes. Preserve
sale ID reconciliation and transactional guarantees, and automate recovery
of exports left in staging after an interrupted publish.

## Later milestones

Consider an API or dashboard when there is a concrete need for interactive
reporting.
