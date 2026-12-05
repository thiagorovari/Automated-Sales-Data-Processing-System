import logging
from decimal import Decimal

import pytest
from salessystem import main

from src.sales_analysis import calculate_results, read_csv, validate_csv

HEADER = "sale_id,product,quantity,unit_price,date"


def test_mixed_csv_batch(tmp_path, capsys, caplog):
    path = tmp_path / "mixed sales.csv"
    path.write_text(
        f"{HEADER}\n"
        '1,"Pen, blue",3,0.10,2024-02-29\n'
        "2,,0,NaN,2025-02-29\n"
        "001,Duplicate,1,10.00,2026-11-18\n"
        "3,Short,2,4.20\n"
        "4,Long,2,4.20,2026-11-18,extra\n"
        '5,"Pen, blue",2,0.05,2026-11-18\n',
        encoding="utf-8-sig",
    )
    original_bytes = path.read_bytes()
    with caplog.at_level(logging.INFO):
        assert main([str(path)]) == 0

    report = capsys.readouterr().out
    assert "Total sales processed: 2" in report
    assert "Total Revenue: R$0.40" in report
    assert "- Pen, blue: R$ 0.40" in report
    assert "Accepted 2 records, rejected 4" in caplog.text
    assert "Rejected data record 2" in caplog.text
    assert "Quantity must be a positive integer" in caplog.text
    assert "Duplicate sale ID" in caplog.text
    assert "more fields than the CSV header" in caplog.text
    assert path.read_bytes() == original_bytes

    rows = read_csv(path)
    assert rows[3]["date"] is None
    assert rows[4][None] == ["extra"]
    valid, _ = validate_csv(rows)
    assert calculate_results(valid)["individual_sale_values"] == [
        Decimal("0.30"),
        Decimal("0.10"),
    ]


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        (None, "Could not read"),
        (b"\xff", "utf-8"),
        (b"", "Missing required CSV columns"),
        (b"sale_id,product,quantity,date\n", "unit_price"),
        (f"{HEADER},product\n".encode(), "duplicate column names"),
        (f'{HEADER}\n1,"Unclosed product\n'.encode(), "Malformed CSV"),
    ],
)
def test_cli_reports_unreadable_files(tmp_path, capsys, caplog, contents, message):
    path = tmp_path / "sales.csv"
    if contents is not None:
        path.write_bytes(contents)

    assert main([str(path)]) == 1
    assert capsys.readouterr().out == ""
    assert message in caplog.text


def test_header_only_file_produces_empty_report(tmp_path, capsys):
    path = tmp_path / "sales.csv"
    path.write_text(f"{HEADER}\n", encoding="utf-8")

    assert main([str(path)]) == 0
    assert "Total sales processed: 0" in capsys.readouterr().out
