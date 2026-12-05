"""Create import history and persistent sales."""

from alembic import op
import sqlalchemy as sa

revision = "0001_sales_persistence"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sales_imports",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("source_name", sa.Text, nullable=False),
        sa.Column("source_sha256", sa.Text),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("total_records", sa.BigInteger),
        sa.Column("inserted", sa.BigInteger),
        sa.Column("rejected", sa.BigInteger),
        sa.Column("duplicate", sa.BigInteger),
        sa.Column("conflicting", sa.BigInteger),
        sa.Column("inserted_revenue", sa.Numeric),
        sa.Column("error", sa.Text),
        sa.CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_sales_imports_status",
        ),
        sa.CheckConstraint(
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
    op.create_table(
        "sales",
        sa.Column("sale_id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("product", sa.Text, nullable=False),
        sa.Column("quantity", sa.BigInteger, nullable=False),
        sa.Column("unit_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("import_id", sa.Uuid, nullable=False),
        sa.ForeignKeyConstraint(
            ["import_id"], ["sales_imports.id"], name="fk_sales_import"
        ),
        sa.CheckConstraint("sale_id > 0", name="ck_sales_positive_id"),
        sa.CheckConstraint("quantity > 0", name="ck_sales_positive_quantity"),
        sa.CheckConstraint(
            "unit_price > 0 AND unit_price < 10000000000000000",
            name="ck_sales_positive_price",
        ),
    )
    op.create_index("ix_sales_date_sale_id", "sales", ["date", "sale_id"])
    op.create_index("ix_sales_import_id", "sales", ["import_id"])
    op.create_index("ix_sales_imports_started_at", "sales_imports", ["started_at"])


def downgrade():
    op.drop_table("sales")
    op.drop_table("sales_imports")
