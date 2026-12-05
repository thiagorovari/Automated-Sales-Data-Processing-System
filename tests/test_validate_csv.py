from copy import deepcopy

import pytest

from src.sales_analysis import validate_csv


@pytest.fixture
def valid_sale():
    return {
        "sale_id": "1",
        "product": "Notebook",
        "quantity": "1",
        "unit_price": "0.01",
        "date": "2026-11-18",
    }


def test_validate_csv_accepts_a_valid_sale(valid_sale):
    valid, invalid = validate_csv([valid_sale])

    assert valid == [{**valid_sale, "errors": []}]
    assert invalid == []


@pytest.mark.parametrize(
    ("field", "value", "error_fragment"),
    [
        pytest.param("product", "", "product name", id="empty-product"),
        pytest.param("product", " \t", "product name", id="blank-product"),
        pytest.param("quantity", "0", "positive integer", id="zero-quantity"),
        pytest.param(
            "quantity", "-1", "positive integer", id="negative-quantity"
        ),
        pytest.param(
            "quantity", "1.5", "positive integer", id="fractional-quantity"
        ),
        pytest.param(
            "quantity", "abc", "positive integer", id="text-quantity"
        ),
        pytest.param("unit_price", "-0.01", "unit price", id="negative-price"),
        pytest.param("unit_price", "abc", "unit price", id="text-price"),
        pytest.param("unit_price", "", "unit price", id="empty-price"),
        pytest.param("unit_price", "NaN", "unit price", id="nan-price"),
        pytest.param(
            "unit_price", "Infinity", "unit price", id="infinite-price"
        ),
    ],
)
def test_validate_csv_rejects_invalid_field(
    valid_sale, field, value, error_fragment
):
    valid_sale[field] = value

    valid, invalid = validate_csv([valid_sale])

    assert valid == []
    (rejected_sale,) = invalid
    (error,) = rejected_sale["errors"]
    assert error_fragment in error.lower()


@pytest.mark.parametrize(
    "price", ["0", "-0.00"], ids=["zero", "negative-zero"]
)
def test_validate_csv_rejects_zero_price(valid_sale, price):
    valid_sale["unit_price"] = price

    valid, invalid = validate_csv([valid_sale])

    assert valid == []
    (rejected_sale,) = invalid
    (error,) = rejected_sale["errors"]
    assert "unit price" in error.lower()
    assert "positive" in error.lower() or "greater than zero" in error.lower()


@pytest.mark.parametrize("missing_value", ["absent", "none"])
@pytest.mark.parametrize(
    ("field", "error_fragment"),
    [
        ("product", "product"),
        ("quantity", "quantity"),
        ("unit_price", "unit price"),
        ("date", "date"),
        ("sale_id", "id"),
    ],
)
def test_validate_csv_rejects_missing_field(
    valid_sale, field, error_fragment, missing_value
):
    incomplete_sale = valid_sale.copy()
    if missing_value == "absent":
        del incomplete_sale[field]
    else:
        incomplete_sale[field] = None
    next_sale = {**valid_sale, "sale_id": "2"}

    valid, invalid = validate_csv([incomplete_sale, next_sale])

    assert valid == [{**next_sale, "errors": []}]
    (rejected_sale,) = invalid
    (error,) = rejected_sale["errors"]
    assert error_fragment in error.lower()


def test_validate_csv_collects_multiple_errors_and_continues(valid_sale):
    invalid_sale = {
        **valid_sale,
        "product": "",
        "quantity": "0",
        "unit_price": "abc",
    }

    valid, invalid = validate_csv([invalid_sale, valid_sale])

    assert valid == [{**valid_sale, "errors": []}]
    (rejected_sale,) = invalid
    errors = [error.lower() for error in rejected_sale["errors"]]
    assert len(errors) == 3
    for fragment in ("product name", "quantity", "unit price"):
        assert any(fragment in error for error in errors)


def test_validate_csv_preserves_input_rows(valid_sale):
    invalid_sale = {**valid_sale, "sale_id": "2", "product": ""}
    existing_errors = ["Caller note"]
    invalid_sale["errors"] = existing_errors
    input_rows = [valid_sale, invalid_sale]
    snapshot = deepcopy(input_rows)

    valid, invalid = validate_csv(input_rows)

    assert input_rows == snapshot
    assert invalid_sale["errors"] is existing_errors
    (accepted_sale,) = valid
    (rejected_sale,) = invalid
    assert accepted_sale is not valid_sale
    assert rejected_sale is not invalid_sale
    assert rejected_sale["errors"] is not existing_errors


def test_duplicate_ids_use_numeric_identity_and_only_accepted_rows(valid_sale):
    bad_first_sale = {**valid_sale, "product": ""}
    bad_duplicate = {**valid_sale, "sale_id": "0001", "quantity": "0"}
    next_sale = {**valid_sale, "sale_id": "2"}

    valid, invalid = validate_csv(
        [bad_first_sale, valid_sale, bad_duplicate, next_sale]
    )

    assert [row["sale_id"] for row in valid] == ["1", "2"]
    assert len(invalid[0]["errors"]) == 1
    assert invalid[1]["errors"] == [
        "Quantity must be a positive integer",
        "Duplicate sale ID",
    ]


@pytest.mark.parametrize("invalid_date", ["2026-1-05", "2025-02-29", "20260105"])
def test_dates_must_be_real_and_canonical(valid_sale, invalid_date):
    valid, invalid = validate_csv(
        [
            {**valid_sale, "date": invalid_date},
            {**valid_sale, "date": "2024-02-29"},
        ]
    )

    assert [row["date"] for row in valid] == ["2024-02-29"]
    assert len(invalid[0]["errors"]) == 1
    assert "YYYY-MM-DD" in invalid[0]["errors"][0]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sale_id", "0"),
        ("sale_id", "abc"),
        ("sale_id", True),
        ("quantity", 1.5),
        ("quantity", "1_000"),
        ("unit_price", "1_._0"),
        ("product", 123),
    ],
)
def test_malformed_values_are_rejected_without_coercion(valid_sale, field, value):
    valid, invalid = validate_csv([{**valid_sale, field: value}])

    assert valid == []
    assert len(invalid) == 1
    assert len(invalid[0]["errors"]) == 1
