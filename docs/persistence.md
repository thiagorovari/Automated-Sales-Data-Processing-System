# Persistence architecture

## Data model

| Table | Key and data |
| --- | --- |
| `sales_imports` | UUID primary key, source filename and SHA-256 digest, timestamps, status, reconciliation counts, exact inserted revenue and failure details. |
| `sales` | Source sale ID as a `BIGINT` primary key, product text, `BIGINT` quantity, `NUMERIC(24,8)` unit price, sale date and a foreign key to the first import that stored the sale. |

Product names retain their source text. An index on date and sale ID supports
date-range queries. Additional indexes cover sale-to-import lookup and import
history ordering. Alembic owns schema creation and revision history.

The persistent importer validates prices before insertion so PostgreSQL never
has to round an imported price. Python calculates added revenue with Decimal
using enough precision for the supported quantity, price and batch size.
Historical queries aggregate exact PostgreSQL numeric values. Machine-readable
output represents money as decimal strings.

## Transaction boundaries

`sales_analysis.py` owns the shared CSV parsing and base validation rules.
`batch.py` applies storage limits, classifies records, and writes exports.
`database.py` owns the SQL and schema. The CLI handles configuration and
formats the command results.

A batch transaction creates the import row, inserts sales, and records the
final reconciliation counts. The import's temporary processing state stays
inside the transaction. Inserts visit sale IDs in ascending order to keep
concurrent lock acquisition consistent. Within an ID they follow source order.
PostgreSQL enforces uniqueness and an insert with `ON CONFLICT DO NOTHING`
leaves the existing sale intact. At `READ COMMITTED`, the following query sees
the winning sale and its values determine whether the row is a duplicate or
a conflict. [PostgreSQL transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html)

Parsing errors, writes that fail during the transaction, and staging errors
abort the import. A separate transaction attempts to record the failure with
unavailable reconciliation counts set to null. If the database is unreachable
the command reports that it could not record the failure.

## Report publication and recovery

Both exports are staged under `<output-dir>/.pending-<import-id>/` before the
database commits. Once the commit succeeds, a directory rename publishes the
pair. PostgreSQL and the filesystem commit independently. If the process
stops between those steps or the rename fails, use `history imports` to check
the ID. For a completed import with both files staged, rename the pending
directory to `<import-id>` to publish the original reconciliation. Use the
staged files only after confirming the completed status.

Retrying an import creates a new history entry and classifies already-stored
sales again. Preserve staged files when recovering the first run's insert counts.
The current implementation holds the source and reconciliation results in
memory and writes valid rows individually within the batch transaction.
