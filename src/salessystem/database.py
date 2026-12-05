import os
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    Table,
    Text,
    Uuid,
    create_engine,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

metadata = MetaData()
COUNT_NAMES = ("inserted", "rejected", "duplicate", "conflicting")

imports = Table(
    "sales_imports",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("source_name", Text, nullable=False),
    Column("source_sha256", Text),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
    Column("status", Text, nullable=False),
    Column("total_records", BigInteger),
    *(Column(name, BigInteger) for name in COUNT_NAMES),
    Column("inserted_revenue", Numeric),
    Column("error", Text),
    CheckConstraint(
        "status IN ('processing', 'completed', 'failed')",
        name="ck_sales_imports_status",
    ),
    CheckConstraint(
        "status <> 'completed' OR (source_sha256 IS NOT NULL "
        "AND finished_at IS NOT NULL AND error IS NULL "
        "AND inserted IS NOT NULL AND inserted >= 0 "
        "AND rejected IS NOT NULL AND rejected >= 0 "
        "AND duplicate IS NOT NULL AND duplicate >= 0 "
        "AND conflicting IS NOT NULL AND conflicting >= 0 "
        "AND total_records IS NOT NULL "
        "AND total_records = inserted + rejected + duplicate + conflicting "
        "AND inserted_revenue IS NOT NULL AND inserted_revenue >= 0 "
        "AND inserted_revenue < 'Infinity'::numeric)",
        name="ck_sales_imports_completed",
    ),
)

sales = Table(
    "sales",
    metadata,
    Column("sale_id", BigInteger, primary_key=True, autoincrement=False),
    Column("product", Text, nullable=False),
    Column("quantity", BigInteger, nullable=False),
    Column("unit_price", Numeric(24, 8), nullable=False),
    Column("date", Date, nullable=False),
    Column(
        "import_id",
        Uuid,
        ForeignKey("sales_imports.id", name="fk_sales_import"),
        nullable=False,
    ),
    CheckConstraint("sale_id > 0", name="ck_sales_positive_id"),
    CheckConstraint("quantity > 0", name="ck_sales_positive_quantity"),
    CheckConstraint(
        "unit_price > 0 AND unit_price < 10000000000000000",
        name="ck_sales_positive_price",
    ),
)
Index("ix_sales_date_sale_id", sales.c.date, sales.c.sale_id)
Index("ix_sales_import_id", sales.c.import_id)
Index("ix_sales_imports_started_at", imports.c.started_at)


def database_url(variable="SALESSYSTEM_DATABASE_URL"):
    message = f"Set {variable} to a postgresql+psycopg URL."
    try:
        url = make_url(os.environ.get(variable, ""))
    except (ArgumentError, ValueError):
        raise ValueError(message) from None
    if url.drivername != "postgresql+psycopg":
        raise ValueError(message)
    return url


def database_engine():
    return create_engine(database_url(), isolation_level="READ COMMITTED")


def start_import(connection, batch):
    connection.execute(imports.insert().values(**batch, status="processing"))


def finish_import(connection, import_id, **results):
    connection.execute(
        imports.update().where(imports.c.id == import_id).values(**results)
    )


def record_failed_import(engine, batch, error):
    with engine.begin() as connection:
        connection.execute(
            insert(imports)
            .values(
                **batch,
                status="failed",
                error=error,
                finished_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=[imports.c.id])
        )


def insert_or_read_sale(connection, values, import_id):
    """Return the stored sales fields on ID collision, or None on insert."""
    sale_id = connection.scalar(
        insert(sales)
        .values(**values, import_id=import_id)
        .on_conflict_do_nothing(index_elements=[sales.c.sale_id])
        .returning(sales.c.sale_id)
    )
    if sale_id is not None:
        return None

    # READ COMMITTED gives this statement a fresh snapshot after a concurrent
    # writer commits the sale that prevented the insert.
    return connection.execute(
        select(*(sales.c[key] for key in values))
        .where(sales.c.sale_id == values["sale_id"])
    ).mappings().one()


def sales_totals(connection):
    return connection.execute(
        select(
            func.count().label("sales_count"),
            func.coalesce(func.sum(sales.c.quantity * sales.c.unit_price), 0)
            .label("total_revenue"),
        )
    ).mappings().one()


def revenue_by_product(connection):
    return connection.execute(
        select(
            sales.c.product,
            func.sum(sales.c.quantity * sales.c.unit_price).label("revenue"),
        )
        .group_by(sales.c.product)
        .order_by(sales.c.product)
    ).mappings().all()


def sales_in_range(connection, start, end):
    return connection.execute(
        select(sales)
        .where(sales.c.date.between(start, end))
        .order_by(sales.c.date, sales.c.sale_id)
    ).mappings().all()


def import_history(connection):
    return connection.execute(
        select(imports).order_by(imports.c.started_at.desc(), imports.c.id)
    ).mappings().all()
