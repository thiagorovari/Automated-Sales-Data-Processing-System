import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, localcontext
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from salessystem import batch, database, main
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

HEADER = "sale_id,product,quantity,unit_price,date\n"
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture
def postgres(monkeypatch):
    variable = "SALESSYSTEM_TEST_DATABASE_URL"
    if not os.environ.get(variable):
        pytest.skip(f"Set {variable} to run PostgreSQL integration tests")

    url = database.database_url(variable)
    schema = f"test_{uuid4().hex}"
    admin = create_engine(url, poolclass=NullPool)
    with admin.begin() as connection:
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')

    scoped_url = url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv(
        "SALESSYSTEM_DATABASE_URL", scoped_url.render_as_string(hide_password=False)
    )
    engine = database.database_engine()
    migration = Config(str(ALEMBIC_INI))
    try:
        command.upgrade(migration, "head")
        yield engine, migration
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        admin.dispose()


def test_import_cli_reconciles_repeats_and_queries_history(postgres, tmp_path, capsys):
    def invoke(*args):
        assert main(list(args)) == 0
        return json.loads(capsys.readouterr().out)

    source = tmp_path / "mixed.csv"
    source.write_text(
        HEADER
        + "001,Pen,3,0.10,2024-02-29\n"
        + "1,Pen,3,0.100000000,2024-02-29\n"
        + "1,Pen,4,0.10,2024-02-29\n"
        + "2,,0,10,2024-02-29\n"
        + "3,Paper,9223372036854775807,9999999999999999.99999999,2024-03-01\n",
        encoding="utf-8-sig",
    )
    originals = source.read_bytes()
    args = ("import", str(source), "--output-dir", str(tmp_path / "reports"))
    first = invoke(*args)
    second = invoke(*args)
    assert first["id"] != second["id"]
    assert [first[key] for key in database.COUNT_NAMES] == [2, 1, 1, 1]
    assert [second[key] for key in database.COUNT_NAMES] == [0, 1, 3, 1]
    assert source.read_bytes() == originals
    assert Decimal(second["inserted_revenue"]) == 0

    output = Path(first["output_dir"])
    assert "Quantity must be a positive integer" in (output / "rejected.csv").read_text(
        encoding="utf-8"
    )
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["source_sha256"] == hashlib.sha256(originals).hexdigest()
    assert report["records"][2]["errors"] == ["Existing sale ID differs in: quantity"]

    with localcontext(prec=50):
        paper = Decimal("9999999999999999.99999999") * (2**63 - 1)
        expected = paper + Decimal(".30")
    assert Decimal(report["inserted_revenue"]) == expected
    assert Decimal(report["inserted_revenue_by_product"]["Paper"]) == paper
    totals = invoke("history", "totals")
    assert totals["sales_count"] == 2
    assert Decimal(totals["total_revenue"]) == expected
    products = invoke("history", "products")
    assert {row["product"]: Decimal(row["revenue"]) for row in products} == {
        "Paper": paper, "Pen": Decimal("0.30"),
    }
    (sale,) = invoke("history", "sales", "--from", "2024-02-29", "--to", "2024-02-29")
    assert sale["date"] == "2024-02-29"
    assert sale["sale_id"] == 1
    assert sale["quantity"] == 3
    assert Decimal(sale["unit_price"]) == Decimal(".10")
    assert sale["import_id"] == first["id"]
    history = invoke("history", "imports")
    assert [row["id"] for row in history] == [second["id"], first["id"]]
    assert [row["status"] for row in history] == ["completed", "completed"]


def test_database_failure_rolls_back_sales_and_preserves_failure_history(
    postgres, tmp_path, capsys
):
    engine, _ = postgres
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE sales ADD CHECK (quantity <> 7)")
    source = tmp_path / "sales.csv"
    source.write_text(
        HEADER + "1,Pen,1,1,2024-02-29\n2,Pen,7,1,2024-02-29\n",
        encoding="utf-8",
    )
    output = tmp_path / "reports"
    assert main(["import", str(source), "--output-dir", str(output)]) == 1
    assert "IntegrityError" in capsys.readouterr().err
    assert list(output.iterdir()) == []
    with engine.connect() as connection:
        assert database.sales_totals(connection)["sales_count"] == 0
        (failure,) = database.import_history(connection)
    assert failure["status"] == "failed"
    assert failure["inserted"] is None
    assert failure["error"] == "Database operation failed (IntegrityError)"


def test_file_and_export_failures_are_recorded(postgres, tmp_path, monkeypatch):
    engine, _ = postgres
    source = tmp_path / "sales.csv"
    output = tmp_path / "reports"
    source.write_text("invalid header\n", encoding="utf-8")
    with pytest.raises(batch.ImportFailed, match="Missing required CSV columns"):
        batch.run_import(engine, source, output)

    source.write_text(HEADER + "1,Pen,1,1,2024-02-29\n", encoding="utf-8")

    def fail_export(directory, *_):
        (directory / "rejected.csv").write_text("partial", encoding="utf-8")
        raise OSError("Injected export failure")

    monkeypatch.setattr(batch, "write_exports", fail_export)
    with pytest.raises(batch.ImportFailed, match="Injected export failure"):
        batch.run_import(engine, source, output)
    assert list(output.iterdir()) == []
    with engine.connect() as connection:
        assert database.sales_totals(connection)["sales_count"] == 0
        failures = database.import_history(connection)
    assert [row["status"] for row in failures] == ["failed", "failed"]


def test_concurrent_imports_claim_each_sale_once(postgres, tmp_path):
    engine, _ = postgres
    source_a = tmp_path / "a.csv"
    source_b = tmp_path / "b.csv"
    sale_a = "1,Pen,1,0.01,2024-02-29\n"
    sale_b = "2,Paper,2,0.02,2024-02-29\n"
    source_a.write_text(HEADER + sale_a + sale_b, encoding="utf-8")
    source_b.write_text(HEADER + sale_b + sale_a, encoding="utf-8")
    barrier = Barrier(2)

    def import_source(source):
        barrier.wait(timeout=10)
        return batch.run_import(engine, source, tmp_path / "reports")[1]

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(import_source, [source_a, source_b]))
    assert sorted((row["inserted"], row["duplicate"]) for row in outcomes) == [
        (0, 2), (2, 0),
    ]
    with engine.connect() as connection:
        assert database.sales_totals(connection)["total_revenue"] == Decimal(".05")


def test_failed_publish_retains_committed_exports(postgres, tmp_path, monkeypatch):
    engine, _ = postgres
    source = tmp_path / "sales.csv"
    source.write_text(HEADER + "1,Pen,1,1,2024-02-29\n", encoding="utf-8")
    output = tmp_path / "reports"

    def fail_rename(*_):
        raise OSError("Injected rename failure")

    monkeypatch.setattr(Path, "rename", fail_rename)
    with pytest.raises(batch.ImportFailed, match="committed. Could not publish"):
        batch.run_import(engine, source, output)
    with engine.connect() as connection:
        (completed,) = database.import_history(connection)
        assert database.sales_totals(connection)["sales_count"] == 1
    assert completed["status"] == "completed"
    (staging,) = output.iterdir()
    assert staging.name == f'.pending-{completed["id"]}'
    assert {file.name for file in staging.iterdir()} == {"report.json", "rejected.csv"}


def test_initial_migration_is_reversible_and_matches_metadata(postgres):
    engine, migration = postgres
    command.check(migration)
    command.downgrade(migration, "base")
    assert not inspect(engine).has_table("sales")
    assert not inspect(engine).has_table("sales_imports")
    command.upgrade(migration, "head")
    assert inspect(engine).has_table("sales")
    assert inspect(engine).has_table("sales_imports")
