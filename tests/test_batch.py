import csv
import json
from decimal import Decimal

import pytest
from salessystem import main
from salessystem.batch import parse_sale, reconcile, write_exports


def make_row(**overrides):
    return {
        "sale_id": "1",
        "product": "Pen, blue",
        "quantity": "3",
        "unit_price": "0.00000001",
        "date": "2024-02-29",
        **overrides,
    }


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"sale_id": str(2**63)}, "Sale ID must be at most"),
        ({"quantity": str(2**63)}, "Quantity must be at most"),
        ({"unit_price": "1e-9"}, "without rounding"),
        ({"unit_price": "1e100000000"}, "without rounding"),
        ({"unit_price": "1e-100000000"}, "without rounding"),
        ({"unit_price": "10000000000000000"}, "without rounding"),
        ({"product": "Pen\x00"}, "NUL character"),
    ],
)
def test_rejects_values_that_cannot_be_stored_exactly(changes, error):
    sale, errors = parse_sale(make_row(**changes))
    assert sale is None
    assert error in errors[0]


def test_reconciliation_preserves_source_order_and_exports_validation_errors(tmp_path):
    rows = [
        make_row(sale_id="2"),
        make_row(product="", quantity="0", errors="original field"),
        make_row(sale_id="001", unit_price="1e-8"),
        make_row(unit_price="0.00000001000"),
        make_row(product="Pencil"),
    ]
    rows[1][None] = ["extra", "values"]
    stored = {}

    def store(sale):
        previous = stored.get(sale["sale_id"])
        if previous is None:
            stored[sale["sale_id"]] = sale
        return previous

    counts, records, revenue = reconcile(rows, store)
    assert counts == {"inserted": 2, "rejected": 1, "duplicate": 1, "conflicting": 1}
    assert [record["outcome"] for record in records] == [
        "inserted", "rejected", "inserted", "duplicate", "conflicting",
    ]
    assert records[4]["errors"] == ["Existing sale ID differs in: product"]
    assert revenue["total_revenue"] == Decimal("0.00000006")

    columns = [*rows[0], "errors"]
    for row in rows:
        row.setdefault("errors", None)
    write_exports(tmp_path, columns, rows, {"records": records, **revenue})
    with (tmp_path / "rejected.csv").open(encoding="utf-8", newline="") as file:
        (rejected,) = list(csv.DictReader(file))
    assert rejected["record_number"] == "2"
    assert rejected["source.errors"] == "original field"
    assert json.loads(rejected["extra_fields"]) == ["extra", "values"]
    assert len(json.loads(rejected["errors"])) == 3
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["total_revenue"] == "0.00000006"


def test_history_requires_configuration(monkeypatch, capsys):
    monkeypatch.delenv("SALESSYSTEM_DATABASE_URL", raising=False)
    assert main(["history", "totals"]) == 1
    assert "SALESSYSTEM_DATABASE_URL" in capsys.readouterr().err


@pytest.mark.parametrize("start", ["20240201", "2024-02-30", "2024-03-01"])
def test_history_rejects_invalid_date_ranges(start):
    with pytest.raises(SystemExit) as error:
        main(["history", "sales", "--from", start, "--to", "2024-02-29"])
    assert error.value.code == 2
