import csv
import hashlib
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from . import database
from .sales_analysis import calculate_results, read_csv_stream, validation_errors

MAX_BIGINT = 2**63 - 1
PRICE_SCALE = Decimal("0.00000001")


class ImportFailed(Exception):
    """Report an import failure using a sanitized message."""


def parse_sale(row):
    errors = validation_errors(row)
    if errors:
        return None, errors

    sale_id = int(row["sale_id"])
    quantity = int(row["quantity"])
    price = Decimal(row["unit_price"])
    _, digits, exponent = price.as_tuple()
    if sale_id > MAX_BIGINT:
        errors.append(f"Sale ID must be at most {MAX_BIGINT}")
    if quantity > MAX_BIGINT:
        errors.append(f"Quantity must be at most {MAX_BIGINT}")
    if "\x00" in row["product"]:
        errors.append("Product name must not contain a NUL character")
    has_extra_fraction = exponent < -8 and any(digits[exponent + 8:])
    if price.adjusted() >= 16 or has_extra_fraction:
        errors.append(
            "Unit price must fit 16 integer and 8 fractional digits "
            "without rounding"
        )
    if errors:
        return None, errors

    with localcontext(prec=24):
        price = price.quantize(PRICE_SCALE)
    return {
        "sale_id": sale_id,
        "product": row["product"],
        "quantity": quantity,
        "unit_price": price,
        "date": date.fromisoformat(row["date"]),
    }, []


def reconcile(rows, store_sale):
    """Classify rows and calculate revenue for newly stored sales."""
    results = []
    candidates = []
    for number, row in enumerate(rows, 1):
        sale, errors = parse_sale(row)
        result = {
            "record_number": number,
            "sale_id": row.get("sale_id") if errors else sale["sale_id"],
            "outcome": "rejected" if errors else None,
            "errors": errors,
        }
        results.append(result)
        if sale is not None:
            candidates.append((sale, result))

    counts = dict.fromkeys(database.COUNT_NAMES, 0)
    counts["rejected"] = len(rows) - len(candidates)
    inserted = []
    # Acquire IDs in a consistent order across imports. The stable sort keeps
    # the source order when the same ID occurs more than once in a file.
    candidates.sort(key=lambda item: item[0]["sale_id"])
    for sale, result in candidates:
        stored = store_sale(sale)
        if stored is None:
            outcome = "inserted"
            inserted.append(sale)
        else:
            fields = [
                name for name, value in sale.items() if stored[name] != value
            ]
            outcome = "conflicting" if fields else "duplicate"
            if fields:
                result["errors"].append(
                    "Existing sale ID differs in: " + ", ".join(fields)
                )
        result["outcome"] = outcome
        counts[outcome] += 1

    # A product of a 19-digit quantity and 24-digit price needs up to
    # 43 digits. Summing the batch can add at most len(str(count)) digits.
    with localcontext(prec=43 + len(str(len(inserted)))):
        revenue = calculate_results(inserted)
    return counts, results, revenue


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"Unexpected report value: {type(value).__name__}")


def json_report(value):
    return json.dumps(value, default=_json_value, indent=2)


def write_exports(directory, columns, rows, report):
    rejected_csv = directory / "rejected.csv"
    with rejected_csv.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "record_number", "outcome", "errors", "extra_fields",
            *(f"source.{column}" for column in columns),
        ])
        for row, result in zip(rows, report["records"], strict=True):
            if result["outcome"] == "rejected":
                writer.writerow([
                    result["record_number"],
                    result["outcome"],
                    json.dumps(result["errors"], ensure_ascii=False),
                    json.dumps(row.get(None, []), ensure_ascii=False),
                    *(row[column] for column in columns),
                ])
    (directory / "report.json").write_text(
        json_report(report) + "\n", encoding="utf-8"
    )


def run_import(engine, source: Path, output_dir: Path):
    batch = {
        "id": uuid4(),
        "source_name": source.name,
        "source_sha256": None,
        "started_at": datetime.now(UTC),
    }
    import_id = batch["id"]
    stage = None
    exports_ready = False
    try:
        contents = source.read_bytes()
        batch["source_sha256"] = hashlib.sha256(contents).hexdigest()
        with io.TextIOWrapper(
            io.BytesIO(contents), encoding="utf-8-sig", newline=""
        ) as file:
            columns, rows = read_csv_stream(file)

        output_dir.mkdir(parents=True, exist_ok=True)
        pending = output_dir / f".pending-{import_id}"
        pending.mkdir()
        stage = pending
        with engine.begin() as connection:
            database.start_import(connection, batch)
            counts, records, revenue = reconcile(
                rows,
                lambda sale: database.insert_or_read_sale(
                    connection, sale, import_id
                ),
            )
            summary = {
                "status": "completed",
                "finished_at": datetime.now(UTC),
                "total_records": len(rows),
                "inserted_revenue": revenue["total_revenue"],
                **counts,
            }
            database.finish_import(connection, import_id, **summary)
            report = {
                **batch,
                **summary,
                "inserted_revenue_by_product": revenue["revenue_by_product"],
                "records": records,
            }
            write_exports(stage, columns, rows, report)
            exports_ready = True
    except (OSError, ValueError, SQLAlchemyError) as error:
        if isinstance(error, SQLAlchemyError):
            message = f"Database operation failed ({type(error).__name__})"
        else:
            message = str(error)
        try:
            database.record_failed_import(engine, batch, message)
        except SQLAlchemyError:
            message += ". Could not record the failure in import history"
        if stage is not None:
            if exports_ready:
                # A lost commit acknowledgement can leave the status uncertain.
                message += (
                    f". Check import history before using exports in {stage}"
                )
            else:
                try:
                    for filename in ("rejected.csv", "report.json"):
                        (stage / filename).unlink(missing_ok=True)
                    stage.rmdir()
                except OSError:
                    message += f". Could not remove incomplete files in {stage}"
        raise ImportFailed(f"Import {import_id}: {message}") from None

    destination = output_dir / str(import_id)
    try:
        stage.rename(destination)
    except OSError:
        raise ImportFailed(
            f"Import {import_id} committed. Could not publish exports. "
            f"Both files are in {stage}"
        ) from None
    return destination, summary
