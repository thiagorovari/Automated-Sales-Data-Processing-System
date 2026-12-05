import argparse
import csv
import logging
import sys
from datetime import date
from decimal import Decimal, DecimalException, InvalidOperation

LOGGER = logging.getLogger(__name__)
REQUIRED_FIELDS = {"sale_id", "product", "quantity", "unit_price", "date"}


def read_csv(path):
    """Read a UTF-8 CSV without changing its field values."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        return read_csv_stream(file)[1]


def read_csv_stream(file):
    reader = csv.DictReader(file, strict=True)
    try:
        fields = reader.fieldnames or []
        missing = REQUIRED_FIELDS.difference(fields)
        if missing:
            raise ValueError(
                "Missing required CSV columns: " + ", ".join(sorted(missing))
            )
        if len(fields) != len(set(fields)):
            raise ValueError("CSV header contains duplicate column names")
        return fields, list(reader)
    except csv.Error as error:
        raise ValueError(
            f"Malformed CSV at or near line {reader.reader.line_num}: {error}"
        ) from error


def _positive_integer(value):
    if type(value) is int:
        return value if value > 0 else None
    if not isinstance(value, str) or "_" in value:
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return number if number > 0 else None


def _valid_price(value):
    if isinstance(value, str) and "_" in value:
        return False
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        return False
    try:
        price = Decimal(value)
    except InvalidOperation:
        return False
    return price.is_finite() and price > 0


def _valid_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validation_errors(row, seen_ids=()):
    errors = []
    product = row.get("product")
    sale_id = _positive_integer(row.get("sale_id"))

    if _positive_integer(row.get("quantity")) is None:
        errors.append("Quantity must be a positive integer")
    if not isinstance(product, str) or not product.strip():
        errors.append("Product name must be non-empty text")
    if not _valid_price(row.get("unit_price")):
        errors.append("Unit price must be a finite, positive number")
    if not _valid_date(row.get("date")):
        errors.append("Sales date must be a valid date in format YYYY-MM-DD")
    if sale_id is None:
        errors.append("Sale ID must be a positive integer")
    elif sale_id in seen_ids:
        errors.append("Duplicate sale ID")
    if None in row:
        errors.append("Record has more fields than the CSV header")
    return errors


def validate_csv(data):
    """Return copies of accepted and rejected rows with their validation errors."""
    valid = []
    invalid = []
    seen_ids = set()

    for record_number, row in enumerate(data, start=1):
        errors = validation_errors(row, seen_ids)

        checked_row = row.copy()
        checked_row["errors"] = errors
        if errors:
            invalid.append(checked_row)
            LOGGER.warning(
                "Rejected data record %d (%s)", record_number, ", ".join(errors)
            )
        else:
            seen_ids.add(_positive_integer(row["sale_id"]))
            valid.append(checked_row)

    return valid, invalid


def calculate_results(data):
    """Calculate revenue from accepted sales using Decimal arithmetic."""
    sale_values = []
    revenue_by_product = {}
    for row in data:
        row_revenue = int(row["quantity"]) * Decimal(row["unit_price"])
        sale_values.append(row_revenue)
        product = row["product"]
        if product in revenue_by_product:
            revenue_by_product[product] += row_revenue
        else:
            revenue_by_product[product] = row_revenue

    return {
        "individual_sale_values": sale_values,
        "total_revenue": sum(sale_values, Decimal("0.00")),
        "revenue_by_product": revenue_by_product,
        "sales_count": len(sale_values),
    }


def display_report(results):
    print("====== SALES REPORT ======\n")
    print(f"Total sales processed: {results['sales_count']}")
    print(f"Total Revenue: R${results['total_revenue']:.2f}\n")
    print("Revenue by product:")
    for product, revenue in results["revenue_by_product"].items():
        print(f"- {product}: R$ {revenue:.2f}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in {"import", "history"}:
        from .persistence_cli import main as persistence_main

        return persistence_main(argv)

    parser = argparse.ArgumentParser(
        description="Validate and report on sales CSV data.",
        epilog="Use 'salessystem import --help' for persistent imports or "
        "'salessystem history --help' for historical queries.",
    )
    parser.add_argument("csv_path", help="Path to a UTF-8 sales CSV")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    LOGGER.info("Reading %s", args.csv_path)
    try:
        rows = read_csv(args.csv_path)
    except (OSError, ValueError) as error:
        LOGGER.error("Could not read %s (%s)", args.csv_path, error)
        return 1

    valid, invalid = validate_csv(rows)
    LOGGER.info("Accepted %d records, rejected %d", len(valid), len(invalid))
    try:
        results = calculate_results(valid)
    except DecimalException as error:
        LOGGER.error("Could not calculate revenue (%s)", type(error).__name__)
        return 1
    display_report(results)
    return 0
