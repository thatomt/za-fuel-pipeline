from dataclasses import asdict, fields, replace
from datetime import date
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from za_fuel_pipeline.load.cpi_silver_schema import (
    CPI_INDEX_PRECISION,
    CPI_INDEX_SCALE,
    CPI_SILVER_SCHEMA,
    CPI_SILVER_SCHEMA_VERSION,
    INFLATION_RATE_PRECISION,
    INFLATION_RATE_SCALE,
)
from za_fuel_pipeline.transform.cpi_records import (
    CpiObservation,
)


@pytest.fixture
def observation() -> CpiObservation:
    """Create a representative CPI observation."""

    return CpiObservation(
        observation_date=date(2025, 1, 1),
        year=2025,
        month=1,
        series_id="headline_cpi",
        series_name="Headline CPI",
        series_group="headline",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        source_description="",
        source_detail=None,
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        source_start_period="2008 01",
        raw_index_value="100.5",
        index_value=Decimal("100.5"),
        mom_inflation_pct=Decimal("0.5000"),
        yoy_inflation_pct=Decimal("4.1234"),
        is_missing=False,
        source_dataset_id="cpi_history_test",
        source_file="cpi_history_test.zip",
        source_url="https://www.statssa.gov.za/test.zip",
        source_sha256="a" * 64,
        source_workbook="CPI history.xlsx",
        source_worksheet="Excel table from 2008",
        source_row=14,
        source_period_header="MO012025",
    )


# Schema structure


def test_schema_is_arrow_schema() -> None:
    assert isinstance(CPI_SILVER_SCHEMA, pa.Schema)


def test_schema_version() -> None:
    assert CPI_SILVER_SCHEMA_VERSION == "1.0"


def test_schema_field_count() -> None:
    assert len(CPI_SILVER_SCHEMA) == 28


def test_schema_matches_dataclass_fields() -> None:
    expected = [field.name for field in fields(CpiObservation)]

    assert CPI_SILVER_SCHEMA.names == expected


def test_schema_has_unique_field_names() -> None:
    names = CPI_SILVER_SCHEMA.names

    assert len(names) == len(set(names))


# Column data types


@pytest.mark.parametrize(
    ("name", "expected_type"),
    [
        ("observation_date", pa.date32()),
        ("year", pa.int16()),
        ("month", pa.int8()),
        ("series_id", pa.string()),
        ("series_name", pa.string()),
        ("series_group", pa.string()),
        ("source_series_id", pa.string()),
        ("source_category", pa.string()),
        ("source_description", pa.string()),
        ("source_detail", pa.string()),
        ("geography", pa.string()),
        ("measurement_type", pa.string()),
        ("index_base_period", pa.string()),
        ("frequency", pa.string()),
        ("source_start_period", pa.string()),
        ("raw_index_value", pa.string()),
        ("index_value", pa.decimal128(18, 6)),
        ("mom_inflation_pct", pa.decimal128(24, 10)),
        ("yoy_inflation_pct", pa.decimal128(24, 10)),
        ("is_missing", pa.bool_()),
        ("source_dataset_id", pa.string()),
        ("source_file", pa.string()),
        ("source_url", pa.string()),
        ("source_sha256", pa.string()),
        ("source_workbook", pa.string()),
        ("source_worksheet", pa.string()),
        ("source_row", pa.int32()),
        ("source_period_header", pa.string()),
    ],
)
def test_column_data_type(
    name: str,
    expected_type: Any,
) -> None:
    assert CPI_SILVER_SCHEMA.field(name).type == expected_type


# Decimal precision


def test_index_precision_constants() -> None:
    assert CPI_INDEX_PRECISION == 18
    assert CPI_INDEX_SCALE == 6


def test_inflation_precision_constants() -> None:
    assert INFLATION_RATE_PRECISION == 24
    assert INFLATION_RATE_SCALE == 10


def test_index_decimal_precision() -> None:
    field_type = CPI_SILVER_SCHEMA.field("index_value").type

    assert field_type.precision == CPI_INDEX_PRECISION
    assert field_type.scale == CPI_INDEX_SCALE


@pytest.mark.parametrize(
    "name",
    [
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ],
)
def test_inflation_decimal_precision(
    name: str,
) -> None:
    field_type = CPI_SILVER_SCHEMA.field(name).type

    assert field_type.precision == INFLATION_RATE_PRECISION

    assert field_type.scale == INFLATION_RATE_SCALE


# Nullability


def test_nullable_fields() -> None:
    nullable = {field.name for field in CPI_SILVER_SCHEMA if field.nullable}

    assert nullable == {
        "source_description",
        "source_detail",
        "raw_index_value",
        "index_value",
        "mom_inflation_pct",
        "yoy_inflation_pct",
    }


def test_nonnullable_field_count() -> None:
    required = [field for field in CPI_SILVER_SCHEMA if not field.nullable]

    assert len(required) == 22


@pytest.mark.parametrize(
    "name",
    [
        "observation_date",
        "series_id",
        "is_missing",
        "source_dataset_id",
        "source_sha256",
        "source_row",
        "source_period_header",
    ],
)
def test_required_fields_are_nonnullable(
    name: str,
) -> None:
    assert CPI_SILVER_SCHEMA.field(name).nullable is False


# Schema metadata


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (b"schema_version", b"1.0"),
        (b"dataset", b"inflation"),
        (b"layer", b"silver"),
        (b"provider", b"Statistics South Africa"),
        (b"publication_code", b"P0141"),
        (b"country", b"South Africa"),
        (b"geography", b"All urban areas"),
        (b"measurement_type", b"Index"),
        (b"index_base_period", b"Dec 2024 = 100"),
        (b"frequency", b"monthly"),
        (b"primary_key", b"observation_date,series_id"),
        (b"index_unit", b"index_points"),
        (b"inflation_rate_unit", b"percentage"),
        (
            b"inflation_rate_method",
            b"Calculated from published CPI indices",
        ),
        (b"source_row_indexing", b"one-based"),
        (b"source_period_header_format", b"MOMMYYYY"),
    ],
)
def test_schema_metadata(
    key: bytes,
    expected: bytes,
) -> None:
    assert CPI_SILVER_SCHEMA.metadata[key] == expected


# Arrow table construction


def test_construct_arrow_table(
    observation: CpiObservation,
) -> None:
    table = pa.Table.from_pylist(
        [asdict(observation)],
        schema=CPI_SILVER_SCHEMA,
    )

    table.validate(full=True)

    assert table.num_rows == 1
    assert table.num_columns == 28

    assert table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    )


def test_observation_round_trip(
    observation: CpiObservation,
) -> None:
    original = asdict(observation)

    table = pa.Table.from_pylist(
        [original],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.to_pylist() == [original]


def test_multiple_observations(
    observation: CpiObservation,
) -> None:
    second = replace(
        observation,
        observation_date=date(2025, 2, 1),
        month=2,
        source_period_header="MO022025",
        raw_index_value="101.2",
        index_value=Decimal("101.2"),
    )

    rows = [
        asdict(observation),
        asdict(second),
    ]

    table = pa.Table.from_pylist(
        rows,
        schema=CPI_SILVER_SCHEMA,
    )

    table.validate(full=True)

    assert table.num_rows == 2
    assert table.to_pylist() == rows


def test_empty_arrow_table() -> None:
    table = pa.Table.from_pylist(
        [],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.num_rows == 0
    assert table.num_columns == 28

    assert table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    )


# Decimal value preservation


@pytest.mark.parametrize(
    "value",
    [
        Decimal("24.6"),
        Decimal("100"),
        Decimal("144.6"),
        Decimal("100.123456"),
        Decimal("0.000001"),
        Decimal("999999999999.999999"),
    ],
)
def test_index_value_preserved(
    observation: CpiObservation,
    value: Decimal,
) -> None:
    record = replace(
        observation,
        index_value=value,
        raw_index_value=str(value),
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    restored = table.column("index_value").to_pylist()[0]

    assert isinstance(restored, Decimal)
    assert restored == value
    assert restored.as_tuple().exponent == -6


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0"),
        Decimal("4.1234"),
        Decimal("-26.7802"),
        Decimal("56.2814"),
        Decimal("0.1234567890"),
        Decimal("-0.1234567890"),
        Decimal("0.0000000001"),
    ],
)
def test_inflation_values_preserved(
    observation: CpiObservation,
    value: Decimal,
) -> None:
    record = replace(
        observation,
        mom_inflation_pct=value,
        yoy_inflation_pct=value,
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    for name in [
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ]:
        restored = table.column(name).to_pylist()[0]

        assert isinstance(restored, Decimal)
        assert restored == value
        assert restored.as_tuple().exponent == -10


# Optional and missing values


def test_optional_source_metadata(
    observation: CpiObservation,
) -> None:
    record = replace(
        observation,
        source_description=None,
        source_detail=None,
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.column("source_description").null_count == 1

    assert table.column("source_detail").null_count == 1

    assert table.to_pylist() == [asdict(record)]


def test_empty_description_preserved(
    observation: CpiObservation,
) -> None:
    table = pa.Table.from_pylist(
        [asdict(observation)],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.column("source_description").to_pylist() == [""]

    assert table.column("source_detail").to_pylist() == [None]


def test_missing_index_representation(
    observation: CpiObservation,
) -> None:
    record = replace(
        observation,
        raw_index_value=None,
        index_value=None,
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=True,
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    for name in [
        "raw_index_value",
        "index_value",
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ]:
        assert table.column(name).null_count == 1

    assert table.column("is_missing").to_pylist() == [True]

    assert table.to_pylist() == [asdict(record)]


def test_missing_historical_comparisons(
    observation: CpiObservation,
) -> None:
    record = replace(
        observation,
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.column("index_value").null_count == 0

    assert table.column("mom_inflation_pct").null_count == 1

    assert table.column("yoy_inflation_pct").null_count == 1

    assert table.column("is_missing").to_pylist() == [False]


def test_required_columns_have_no_nulls(
    observation: CpiObservation,
) -> None:
    table = pa.Table.from_pylist(
        [asdict(observation)],
        schema=CPI_SILVER_SCHEMA,
    )

    for field in CPI_SILVER_SCHEMA:
        if not field.nullable:
            assert table.column(field.name).null_count == 0


# Incompatible numerical values


@pytest.mark.parametrize(
    "value",
    [
        Decimal("100.1234567"),
        Decimal("0.0000001"),
        Decimal("1000000000000"),
    ],
)
def test_incompatible_index_precision_rejected(
    observation: CpiObservation,
    value: Decimal,
) -> None:
    record = replace(
        observation,
        index_value=value,
    )

    with pytest.raises(pa.ArrowInvalid):
        pa.Table.from_pylist(
            [asdict(record)],
            schema=CPI_SILVER_SCHEMA,
        )


@pytest.mark.parametrize(
    "name",
    [
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ],
)
def test_excessive_inflation_scale_rejected(
    observation: CpiObservation,
    name: str,
) -> None:
    row = asdict(observation)

    row[name] = Decimal("0.12345678901")

    with pytest.raises(pa.ArrowInvalid):
        pa.Table.from_pylist(
            [row],
            schema=CPI_SILVER_SCHEMA,
        )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("year", 32768),
        ("month", 128),
        ("source_row", 2147483648),
    ],
)
def test_integer_overflow_rejected(
    observation: CpiObservation,
    name: str,
    value: int,
) -> None:
    row = asdict(observation)
    row[name] = value

    with pytest.raises((pa.ArrowInvalid, OverflowError)):
        pa.Table.from_pylist(
            [row],
            schema=CPI_SILVER_SCHEMA,
        )


# Source lineage preservation


def test_source_lineage_preserved(
    observation: CpiObservation,
) -> None:
    table = pa.Table.from_pylist(
        [asdict(observation)],
        schema=CPI_SILVER_SCHEMA,
    )

    restored = table.to_pylist()[0]
    original = asdict(observation)

    for name in [
        "source_dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
        "source_workbook",
        "source_worksheet",
        "source_row",
        "source_period_header",
    ]:
        assert restored[name] == original[name]


def test_unicode_source_metadata(
    observation: CpiObservation,
) -> None:
    record = replace(
        observation,
        source_description="CPI — café",
    )

    table = pa.Table.from_pylist(
        [asdict(record)],
        schema=CPI_SILVER_SCHEMA,
    )

    assert table.column("source_description").to_pylist() == ["CPI — café"]


def test_arrow_conversion_preserves_input(
    observation: CpiObservation,
) -> None:
    row = asdict(observation)
    original = row.copy()

    pa.Table.from_pylist(
        [row],
        schema=CPI_SILVER_SCHEMA,
    )

    assert row == original
