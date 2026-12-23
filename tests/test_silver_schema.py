from dataclasses import asdict, fields, replace
from datetime import date
from decimal import Decimal

import pyarrow as pa
import pytest

from za_fuel_pipeline.load.silver_schema import (
    FUEL_PRICE_SCHEMA,
    SILVER_SCHEMA_VERSION,
)
from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord


def test_schema_field_count() -> None:
    assert len(FUEL_PRICE_SCHEMA) == 22


def test_schema_matches_record_model() -> None:
    expected = [field.name for field in fields(FuelPriceRecord)]

    assert FUEL_PRICE_SCHEMA.names == expected


def test_unique_field_names() -> None:
    names = FUEL_PRICE_SCHEMA.names

    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    ("column", "expected_type"),
    [
        ("price_date", pa.date32()),
        ("year", pa.int16()),
        ("month", pa.int8()),
        ("series_id", pa.string()),
        ("fuel_type", pa.string()),
        ("fuel_grade", pa.string()),
        ("region", pa.string()),
        ("source_region", pa.string()),
        ("source_product", pa.string()),
        ("price_basis", pa.string()),
        ("raw_price", pa.string()),
        ("price_cents_per_litre", pa.decimal128(12, 3)),
        ("price_zar_per_litre", pa.decimal128(12, 5)),
        ("is_missing", pa.bool_()),
        ("source_dataset_id", pa.string()),
        ("source_file", pa.string()),
        ("source_url", pa.string()),
        ("source_sha256", pa.string()),
        ("source_page", pa.int32()),
        ("source_table", pa.int32()),
        (
            "source_rows",
            pa.list_(pa.field("element", pa.int32(), nullable=False)),
        ),
        ("source_column", pa.int8()),
    ],
)
def test_field_types(
    column: str,
    expected_type: pa.DataType,
) -> None:
    assert FUEL_PRICE_SCHEMA.field(column).type == expected_type


def test_nullable_fields() -> None:
    nullable = {field.name for field in FUEL_PRICE_SCHEMA if field.nullable}

    assert nullable == {
        "raw_price",
        "price_cents_per_litre",
        "price_zar_per_litre",
    }


def test_schema_metadata() -> None:
    metadata = FUEL_PRICE_SCHEMA.metadata

    assert metadata is not None
    assert metadata[b"schema_version"] == (SILVER_SCHEMA_VERSION.encode("utf-8"))
    assert metadata[b"dataset"] == b"fuel_prices"
    assert metadata[b"layer"] == b"silver"
    assert metadata[b"country"] == b"South Africa"
    assert metadata[b"currency"] == b"ZAR"
    assert metadata[b"frequency"] == b"monthly"
    assert metadata[b"primary_key"] == b"price_date,series_id"


def test_source_indexing_metadata() -> None:
    metadata = FUEL_PRICE_SCHEMA.metadata

    assert metadata is not None
    assert metadata[b"source_row_indexing"] == b"zero-based"
    assert metadata[b"source_column_indexing"] == b"zero-based"


def test_table_from_records(
    valid_records: list[FuelPriceRecord],
) -> None:
    table = pa.Table.from_pylist(
        [asdict(record) for record in valid_records],
        schema=FUEL_PRICE_SCHEMA,
    )

    table.validate(full=True)

    assert table.num_rows == 14
    assert table.num_columns == 22
    assert table.schema.equals(
        FUEL_PRICE_SCHEMA,
        check_metadata=True,
    )


def test_decimal_precision(
    valid_records: list[FuelPriceRecord],
) -> None:
    record = replace(
        valid_records[0],
        raw_price="1014.788",
        price_cents_per_litre=Decimal("1014.788"),
        price_zar_per_litre=Decimal("10.14788"),
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=FUEL_PRICE_SCHEMA,
    )

    row = table.to_pylist()[0]

    assert row["price_cents_per_litre"] == Decimal("1014.788")
    assert row["price_zar_per_litre"] == Decimal("10.14788")


def test_missing_prices_preserved(
    valid_records: list[FuelPriceRecord],
) -> None:
    record = replace(
        valid_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=FUEL_PRICE_SCHEMA,
    )

    row = table.to_pylist()[0]

    assert row["raw_price"] is None
    assert row["price_cents_per_litre"] is None
    assert row["price_zar_per_litre"] is None
    assert row["is_missing"] is True


def test_date_preserved(
    valid_records: list[FuelPriceRecord],
) -> None:
    table = pa.Table.from_pylist(
        [asdict(valid_records[0])],
        schema=FUEL_PRICE_SCHEMA,
    )

    value = table.to_pylist()[0]["price_date"]

    assert isinstance(value, date)
    assert value == valid_records[0].price_date


def test_source_lineage_preserved(
    valid_records: list[FuelPriceRecord],
) -> None:
    record = valid_records[0]

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=FUEL_PRICE_SCHEMA,
    )

    row = table.to_pylist()[0]

    assert row["source_dataset_id"] == record.source_dataset_id
    assert row["source_file"] == record.source_file
    assert row["source_url"] == record.source_url
    assert row["source_sha256"] == record.source_sha256
    assert row["source_page"] == record.source_page
    assert row["source_table"] == record.source_table
    assert row["source_rows"] == list(record.source_rows)
    assert row["source_column"] == record.source_column


def test_excess_decimal_precision_rejected(
    valid_records: list[FuelPriceRecord],
) -> None:
    record = replace(
        valid_records[0],
        price_zar_per_litre=Decimal("10.147881"),
    )

    with pytest.raises(pa.ArrowInvalid):
        pa.Table.from_pylist(
            [asdict(record)],
            schema=FUEL_PRICE_SCHEMA,
        )
