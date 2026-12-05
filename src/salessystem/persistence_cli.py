import argparse
import sys
from datetime import date
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from . import database
from .batch import ImportFailed, json_report, run_import


def _calendar_date(value):
    try:
        converted = date.fromisoformat(value)
        if converted.isoformat() == value:
            return converted
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Expected a date in YYYY-MM-DD format")


def main(argv):
    parser = argparse.ArgumentParser(prog="salessystem")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="Import and reconcile a CSV")
    importer.add_argument("csv_path", type=Path)
    importer.add_argument(
        "--output-dir", type=Path, default=Path("reconciliation")
    )

    history = commands.add_parser("history", help="Query sales and imports")
    queries = history.add_subparsers(dest="query", required=True)
    queries.add_parser("totals", help="Get total sales count and revenue")
    queries.add_parser("products", help="Get revenue by product")
    sales = queries.add_parser("sales", help="List sales in a date range")
    sales.add_argument(
        "--from", dest="start", type=_calendar_date, required=True
    )
    sales.add_argument("--to", dest="end", type=_calendar_date, required=True)
    queries.add_parser("imports", help="List completed and failed imports")
    args = parser.parse_args(argv)
    if args.command == "history" and args.query == "sales":
        if args.start > args.end:
            parser.error("--from must be on or before --to")

    try:
        engine = database.database_engine()
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    try:
        if args.command == "import":
            directory, summary = run_import(
                engine, args.csv_path, args.output_dir
            )
            output = {
                "id": directory.name,
                "output_dir": str(directory),
                **summary,
            }
        else:
            with engine.connect() as connection:
                if args.query == "totals":
                    output = dict(database.sales_totals(connection))
                elif args.query == "products":
                    rows = database.revenue_by_product(connection)
                    output = [dict(row) for row in rows]
                elif args.query == "sales":
                    rows = database.sales_in_range(
                        connection, args.start, args.end
                    )
                    output = [dict(row) for row in rows]
                else:
                    rows = database.import_history(connection)
                    output = [dict(row) for row in rows]
    except ImportFailed as error:
        print(error, file=sys.stderr)
        return 1
    except SQLAlchemyError as error:
        print(
            f"Database operation failed ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    print(json_report(output))
    return 0
