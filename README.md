# Sales System Analysis

Validate sales CSVs, reconcile imports against PostgreSQL, and query historical
revenue in Brazilian reais. The original CSV summary also runs without a database.

## Set up the development environment

Run these commands from the project root with uv installed. The project selects
Python 3.11 and locks its dependencies in `uv.lock`.

```powershell
uv sync --locked
uv run pytest
```

If a Windows virtual environment has a broken launcher, close any terminals
using it, rename the local environment, and sync again.

```powershell
Rename-Item -LiteralPath .venv -NewName ".venv.backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
uv sync --locked
uv run pytest
```

## Run a sales report

```powershell
uv run salessystem tests/fixtures/sales_extended.csv
uv run salessystem "path/to/your sales.csv"
```

The bundled example contains 36 sales and produces total revenue of
`R$1175.70`.

Use a comma-separated UTF-8 file with a header. A UTF-8 BOM, reordered columns,
and additional named columns are supported.

| Column | Rule |
| --- | --- |
| `sale_id` | Positive integer. After a sale is accepted, the same numeric ID cannot be accepted again. For example, `1` and `001` are the same ID. |
| `product` | Non-blank text. The original product text is used for grouping. |
| `quantity` | Positive integer. |
| `unit_price` | Finite positive decimal, using a dot for the decimal separator. |
| `date` | Real calendar date in `YYYY-MM-DD` format. |

The report goes to standard output. Logs go to standard error and include the
accepted and rejected counts and all validation errors for each rejected record.
Record numbers start at 1 after the header and skip blank lines. The source file
stays untouched. Only accepted rows reserve IDs. A later row with an accepted ID
gets a duplicate error alongside any other errors.

The command exits with status 0 when it completes a report, including batches
with rejected rows. Unreadable files, invalid headers, and malformed CSV
quoting that prevents reliable record parsing produce an error and exit status
1. The batch is held in memory. Revenue uses Python's standard Decimal
precision, with two decimal places shown in the report.

## Start PostgreSQL

Docker Compose provides PostgreSQL 16 on loopback with a named volume. Copy the
configuration template, then fill in `POSTGRES_USER`, `POSTGRES_PASSWORD`, and
`SALESSYSTEM_DATABASE_URL` in the local, Git-ignored `.env`.

```powershell
Copy-Item .env.example .env
```

Use the URL form `postgresql+psycopg://<user>:<password>@127.0.0.1:<port>/<database>`.
Use the values from the corresponding `POSTGRES_*` settings and percent-encode
special characters in the URL's username or password. Export
`SALESSYSTEM_DATABASE_URL` directly when connecting to an existing PostgreSQL
database.

```powershell
docker compose up -d --wait
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic check
```

`docker compose down` stops the local environment and preserves the volume.

## Import and reconcile a batch

```powershell
uv run --env-file .env salessystem import tests/fixtures/sales_extended.csv --output-dir reconciliation
```

The command prints a JSON summary and writes `report.json` and `rejected.csv`
under `<output-dir>/<import-id>/`. The default output directory is
`reconciliation`. The CSV source stays unchanged. Each attempt gets its own
import ID, and every record in a completed import has one outcome.

| Outcome | Meaning |
| --- | --- |
| `inserted` | Valid sale with a previously unseen ID. |
| `rejected` | Invalid row, with validation messages. |
| `duplicate` | Existing ID with the same product text, quantity, decimal price and date. |
| `conflicting` | Existing ID with a different value in at least one of those fields. The stored sale is preserved. |

Numeric ID variants such as `1` and `001` match. Within one batch, the first
valid row for a new ID establishes its stored values. Persistent imports require
IDs and quantities that fit positive signed 64-bit integers and prices that fit
16 integer and 8 fractional digits exactly. Extra trailing zeros are accepted.

`report.json` includes the source filename and SHA-256 digest, timestamps,
counts, a result for each source record, and the total and per-product revenue
from newly inserted sales. Monetary amounts are decimal strings. `rejected.csv`
contains validation rejections only, with record numbers, JSON arrays for
errors and excess fields, and original CSV fields under `source.*` headers.
Conflicts and duplicates appear in the JSON report.

A completed batch exits with code 0 even if it contains rejected or conflicting
rows. File, database, and export errors exit with code 1. Failed imports appear
in history when the database can record the failure. See
[Persistence architecture](docs/persistence.md) for transaction and export
recovery details.

## Query sales history

All queries return JSON on standard output. Date filters are inclusive.

```powershell
uv run --env-file .env salessystem history totals
uv run --env-file .env salessystem history products
uv run --env-file .env salessystem history sales --from 2024-01-01 --to 2026-12-31
uv run --env-file .env salessystem history imports
```

## Run PostgreSQL integration tests

Set `SALESSYSTEM_TEST_DATABASE_URL` to a disposable PostgreSQL database where
the test role can create schemas. For the local Compose instance, copy the
database URL from your local `.env` into that environment variable or add it to
`.env` under the test variable name. Run the full suite with the following command.

```powershell
uv run --env-file .env pytest
```

The integration tests apply Alembic migrations in isolated schemas and remove
them after each test. They skip when the test URL is unset.
