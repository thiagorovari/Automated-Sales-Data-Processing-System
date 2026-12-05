# Sales System Analysis

Validate a sales CSV and print the accepted sales count, total revenue, and
revenue by product in Brazilian reais.

## Set up the development environment

Run these commands from the project root with uv installed. The project selects
Python 3.11 and locks its development dependencies in `uv.lock`.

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
