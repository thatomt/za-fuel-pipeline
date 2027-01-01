from dataclasses import FrozenInstanceError, fields, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.database.dimension_keys import (
    MAX_BIGINT,
    MAX_INTEGER,
    DimensionKeyLookup,
    build_dimension_key_lookup,
)
from za_fuel_pipeline.database.fuel_fact_records import (
    FuelFactReconciliationReport,
    FuelPriceFactRecord,
    build_fuel_fact_record,
    enforce_fuel_fact_reconciliation,
    generate_fuel_fact_records,
    reconcile_fuel_fact_records,
    validate_decimal_value,
    validate_fact_date_key,
    validate_fuel_fact_record,
    validate_fuel_fact_records,
    validate_source_rows,
    validate_source_text,
)
from za_fuel_pipeline.database.schema import fact_fuel_prices

CHECKSUM = "a" * 64


@pytest.fixture
def lookup() -> DimensionKeyLookup:
    return build_dimension_key_lookup(
        date_rows=[
            {
                "calendar_date": date(2020, 5, 1),
                "date_key": 202005,
            },
            {
                "calendar_date": date(2020, 6, 1),
                "date_key": 202006,
            },
        ],
        series_rows=[
            {
                "series_id": "petrol_93_inland",
                "fuel_series_key": 101,
            },
            {
                "series_id": "petrol_95_inland",
                "fuel_series_key": 102,
            },
        ],
        source_rows=[
            {
                "dataset_id": "fuel_price_history_2020",
                "source_sha256": CHECKSUM,
                "source_key": 1001,
            },
        ],
        series_key_column="fuel_series_key",
    )


@pytest.fixture
def observation() -> dict[str, Any]:
    return {
        "price_date": date(2020, 5, 1),
        "year": 2020,
        "month": 5,
        "series_id": "petrol_93_inland",
        "fuel_type": "petrol",
        "fuel_grade": "93",
        "region": "inland",
        "price_basis": "retail",
        "raw_price": "1202",
        "price_cents_per_litre": Decimal("1202.000"),
        "price_zar_per_litre": Decimal("12.02000"),
        "is_missing": False,
        "source_region": "Inland",
        "source_product": "Leaded Replacement Petrol",
        "source_dataset_id": "fuel_price_history_2020",
        "source_file": "fuel_price_history_2020.pdf",
        "source_url": "https://example.com/fuel.pdf",
        "source_sha256": CHECKSUM,
        "source_page": 1,
        "source_table": 1,
        "source_rows": [15],
        "source_column": 1,
    }


@pytest.fixture
def record(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> FuelPriceFactRecord:
    return build_fuel_fact_record(observation, lookup)


@pytest.fixture
def missing_observation(
    observation: dict[str, Any],
) -> dict[str, Any]:
    return {
        **observation,
        "price_date": date(2020, 6, 1),
        "month": 6,
        "raw_price": None,
        "price_cents_per_litre": None,
        "price_zar_per_litre": None,
        "is_missing": True,
        "source_rows": [16, 17],
    }


@pytest.fixture
def observations(
    observation: dict[str, Any],
    missing_observation: dict[str, Any],
) -> list[dict[str, Any]]:
    return [
        observation,
        {
            **observation,
            "series_id": "petrol_95_inland",
            "fuel_grade": "95",
            "raw_price": "1222",
            "price_cents_per_litre": Decimal("1222.000"),
            "price_zar_per_litre": Decimal("12.22000"),
            "source_product": "Unleaded",
            "source_column": 3,
        },
        missing_observation,
    ]


# Decimal validation


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0.001"),
        Decimal("1202"),
        Decimal("1202.123"),
        Decimal("1202.123000"),
        Decimal("999999999.999"),
    ],
)
def test_valid_cents_precision(value: Decimal) -> None:
    assert validate_decimal_value(value, "price", 12, 3) == value


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0.00001"),
        Decimal("12.02000"),
        Decimal("12.02123"),
        Decimal("9999999.99999"),
    ],
)
def test_valid_zar_precision(value: Decimal) -> None:
    assert validate_decimal_value(value, "price", 12, 5) == value


@pytest.mark.parametrize(
    "value",
    [None, 1202, 12.02, "12.02", True, [], {}],
)
def test_invalid_decimal_types(value: Any) -> None:
    with pytest.raises(ValueError, match="must be a Decimal"):
        validate_decimal_value(value, "price", 12, 3)


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0"),
        Decimal("-0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_nonpositive_or_nonfinite_decimal(
    value: Decimal,
) -> None:
    with pytest.raises(ValueError, match="finite and positive"):
        validate_decimal_value(value, "price", 12, 3)


@pytest.mark.parametrize(
    ("value", "scale"),
    [
        (Decimal("1202.1234"), 3),
        (Decimal("0.0001"), 3),
        (Decimal("12.021234"), 5),
        (Decimal("0.000001"), 5),
    ],
)
def test_decimal_scale_overflow(
    value: Decimal,
    scale: int,
) -> None:
    with pytest.raises(ValueError, match="exceeds database scale"):
        validate_decimal_value(value, "price", 12, scale)


@pytest.mark.parametrize(
    ("value", "scale"),
    [
        (Decimal("1000000000"), 3),
        (Decimal("10000000"), 5),
    ],
)
def test_decimal_precision_overflow(
    value: Decimal,
    scale: int,
) -> None:
    with pytest.raises(ValueError, match="exceeds database precision"):
        validate_decimal_value(value, "price", 12, scale)


# Source text and row coordinates


def test_valid_source_text() -> None:
    assert validate_source_text("Inland", "source_region", 50) == "Inland"


def test_source_text_length_boundary() -> None:
    value = "a" * 50

    assert validate_source_text(value, "field", 50) == value


def test_source_text_overflow() -> None:
    with pytest.raises(ValueError, match="exceeds database length"):
        validate_source_text("a" * 51, "field", 50)


@pytest.mark.parametrize(
    "value",
    [None, 123, "", " ", " Inland", "Inland\x00"],
)
def test_invalid_source_text(value: Any) -> None:
    with pytest.raises(ValueError):
        validate_source_text(value, "source_region", 50)


@pytest.mark.parametrize(
    "value",
    [[0], [15], [15, 16, 17], (15, 16), [MAX_INTEGER]],
)
def test_valid_source_rows(value: Any) -> None:
    assert validate_source_rows(value) == tuple(value)


@pytest.mark.parametrize(
    "value",
    [None, [], (), "15", 15, {}, {15}],
)
def test_invalid_source_row_sequences(value: Any) -> None:
    with pytest.raises(ValueError, match="nonempty sequence"):
        validate_source_rows(value)


@pytest.mark.parametrize(
    "value",
    [[True], [False], [None], ["15"], [15.0]],
)
def test_invalid_source_row_types(value: Any) -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        validate_source_rows(value)


@pytest.mark.parametrize(
    "value",
    [[-1], [MAX_INTEGER + 1]],
)
def test_source_row_range(value: list[int]) -> None:
    with pytest.raises(ValueError, match="outside"):
        validate_source_rows(value)


@pytest.mark.parametrize(
    "value",
    [[15, 15], [16, 15], [17, 15, 16]],
)
def test_unordered_or_duplicate_source_rows(
    value: list[int],
) -> None:
    with pytest.raises(ValueError, match="unique and ordered"):
        validate_source_rows(value)


# Date key validation


@pytest.mark.parametrize(
    "value",
    [190001, 200002, 202005, 210012],
)
def test_valid_fact_date_keys(value: int) -> None:
    validate_fact_date_key(value)


@pytest.mark.parametrize(
    "value",
    [189912, 210101, 99901],
)
def test_invalid_fact_date_year(value: int) -> None:
    with pytest.raises(ValueError, match="invalid year"):
        validate_fact_date_key(value)


@pytest.mark.parametrize(
    "value",
    [202000, 202013, 202099],
)
def test_invalid_fact_date_month(value: int) -> None:
    with pytest.raises(ValueError, match="invalid month"):
        validate_fact_date_key(value)


@pytest.mark.parametrize(
    "value",
    [None, True, "202005", 202005.0, 0, -1],
)
def test_invalid_fact_date_key_types(value: Any) -> None:
    with pytest.raises(ValueError):
        validate_fact_date_key(value)


# Fact record generation


def test_build_fact_record(
    record: FuelPriceFactRecord,
) -> None:
    assert record == FuelPriceFactRecord(
        date_key=202005,
        fuel_series_key=101,
        source_key=1001,
        raw_price="1202",
        price_cents_per_litre=Decimal("1202.000"),
        price_zar_per_litre=Decimal("12.02000"),
        is_missing=False,
        source_region="Inland",
        source_product="Leaded Replacement Petrol",
        source_page=1,
        source_table=1,
        source_rows=(15,),
        source_column=1,
    )


def test_fact_business_key(
    record: FuelPriceFactRecord,
) -> None:
    assert record.business_key == (202005, 101)


def test_fact_record_is_frozen(
    record: FuelPriceFactRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        record.source_key = 999  # type: ignore[misc]


def test_fact_record_schema_compatibility() -> None:
    expected = set(fact_fuel_prices.columns.keys()) - {
        "fuel_price_key",
        "created_at",
        "updated_at",
    }

    assert {field.name for field in fields(FuelPriceFactRecord)} == expected


def test_fact_record_serialization(
    record: FuelPriceFactRecord,
) -> None:
    values = record.to_dict()

    assert len(values) == 13
    assert values["source_rows"] == [15]
    assert isinstance(values["source_rows"], list)
    assert isinstance(values["price_zar_per_litre"], Decimal)
    assert values["source_key"] == 1001


def test_serialization_does_not_mutate_record(
    record: FuelPriceFactRecord,
) -> None:
    values = record.to_dict()
    values["source_rows"].append(999)

    assert record.source_rows == (15,)


def test_missing_fact_generation(
    missing_observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    record = build_fuel_fact_record(
        missing_observation,
        lookup,
    )

    assert record.date_key == 202006
    assert record.is_missing is True
    assert record.raw_price is None
    assert record.price_cents_per_litre is None
    assert record.price_zar_per_litre is None
    assert record.source_rows == (16, 17)


@pytest.mark.parametrize(
    "raw_price",
    ["1202", "1202.000", "1 202,000", " 1202 "],
)
def test_preserve_original_price_format(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    raw_price: str,
) -> None:
    observation["raw_price"] = raw_price

    record = build_fuel_fact_record(observation, lookup)

    assert record.raw_price == raw_price
    assert record.price_cents_per_litre == Decimal("1202")


@pytest.mark.parametrize(
    "value",
    [None, "2020-05-01", datetime(2020, 5, 1)],
)
def test_invalid_observation_date(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    value: Any,
) -> None:
    observation["price_date"] = value

    with pytest.raises(ValueError, match="Invalid fuel observation date"):
        build_fuel_fact_record(observation, lookup)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("year", 2021),
        ("year", "2020"),
        ("year", None),
        ("month", 6),
        ("month", True),
        ("month", "5"),
        ("month", None),
    ],
)
def test_inconsistent_observation_date_metadata(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    field_name: str,
    value: Any,
) -> None:
    observation[field_name] = value

    with pytest.raises(ValueError, match="date metadata is inconsistent"):
        build_fuel_fact_record(observation, lookup)


def test_unknown_observation_date(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    observation["price_date"] = date(2020, 7, 1)
    observation["month"] = 7

    with pytest.raises(ValueError, match="Unknown dimension date"):
        build_fuel_fact_record(observation, lookup)


def test_incorrect_resolved_date_key(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    invalid_lookup = replace(
        lookup,
        date_keys={date(2020, 5, 1): 202006},
    )

    with pytest.raises(ValueError, match="Resolved date key is inconsistent"):
        build_fuel_fact_record(observation, invalid_lookup)


def test_unknown_observation_series(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    observation["series_id"] = "unknown_series"

    with pytest.raises(ValueError, match="Unknown dimension series"):
        build_fuel_fact_record(observation, lookup)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("source_dataset_id", "unknown_dataset"),
        ("source_sha256", "b" * 64),
    ],
)
def test_unknown_observation_source(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    field_name: str,
    value: str,
) -> None:
    observation[field_name] = value

    with pytest.raises(ValueError, match="Unknown source version"):
        build_fuel_fact_record(observation, lookup)


@pytest.mark.parametrize(
    "field_name",
    ["series_id", "source_dataset_id", "source_sha256"],
)
def test_missing_observation_business_key(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    field_name: str,
) -> None:
    del observation[field_name]

    with pytest.raises(ValueError, match="nonempty text"):
        build_fuel_fact_record(observation, lookup)


def test_inconsistent_source_region(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    observation["source_region"] = "Coast"

    with pytest.raises(ValueError, match="Source region does not match"):
        build_fuel_fact_record(observation, lookup)


# Individual fact validation


def test_valid_fact_record(
    record: FuelPriceFactRecord,
) -> None:
    validate_fuel_fact_record(record)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("fuel_series_key", 0),
        ("fuel_series_key", True),
        ("fuel_series_key", MAX_INTEGER + 1),
        ("source_key", -1),
        ("source_key", MAX_BIGINT + 1),
        ("source_page", 0),
        ("source_page", MAX_INTEGER + 1),
        ("source_table", -1),
        ("source_table", True),
        ("source_column", 0),
        ("source_column", 32768),
    ],
)
def test_invalid_fact_keys_and_coordinates(
    record: FuelPriceFactRecord,
    field_name: str,
    value: Any,
) -> None:
    invalid = replace(record, **{field_name: value})

    with pytest.raises(ValueError):
        validate_fuel_fact_record(invalid)


@pytest.mark.parametrize("value", [None, 0, 1, "False", "True"])
def test_invalid_missing_flag(
    record: FuelPriceFactRecord,
    value: Any,
) -> None:
    invalid = replace(record, is_missing=value)

    with pytest.raises(ValueError, match="must be a boolean"):
        validate_fuel_fact_record(invalid)


@pytest.mark.parametrize(
    "field_name",
    [
        "raw_price",
        "price_cents_per_litre",
        "price_zar_per_litre",
    ],
)
def test_missing_fact_with_price_value(
    record: FuelPriceFactRecord,
    field_name: str,
) -> None:
    missing = replace(
        record,
        is_missing=True,
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
    )

    invalid = replace(
        missing,
        **{field_name: getattr(record, field_name)},
    )

    with pytest.raises(ValueError, match="contains price values"):
        validate_fuel_fact_record(invalid)


@pytest.mark.parametrize(
    "value",
    [None, "", " ", 1202, "1202\x00"],
)
def test_available_fact_requires_raw_price(
    record: FuelPriceFactRecord,
    value: Any,
) -> None:
    invalid = replace(record, raw_price=value)

    with pytest.raises(ValueError, match="requires a valid raw price"):
        validate_fuel_fact_record(invalid)


@pytest.mark.parametrize(
    "field_name",
    ["price_cents_per_litre", "price_zar_per_litre"],
)
def test_available_fact_requires_numeric_prices(
    record: FuelPriceFactRecord,
    field_name: str,
) -> None:
    if field_name == "price_cents_per_litre":
        invalid = replace(
            record,
            price_cents_per_litre=None,
        )
    else:
        invalid = replace(
            record,
            price_zar_per_litre=None,
        )

    with pytest.raises(ValueError, match="must be a Decimal"):
        validate_fuel_fact_record(invalid)


def test_inconsistent_price_conversion(
    record: FuelPriceFactRecord,
) -> None:
    invalid = replace(
        record,
        price_zar_per_litre=Decimal("15.02"),
    )

    with pytest.raises(ValueError, match="Inconsistent cents-to-rand"):
        validate_fuel_fact_record(invalid)


def test_raw_price_mismatch(
    record: FuelPriceFactRecord,
) -> None:
    invalid = replace(record, raw_price="1300")

    with pytest.raises(ValueError, match="Raw price does not match"):
        validate_fuel_fact_record(invalid)


def test_unparseable_raw_price(
    record: FuelPriceFactRecord,
) -> None:
    invalid = replace(record, raw_price="invalid price")

    with pytest.raises(ValueError):
        validate_fuel_fact_record(invalid)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("source_region", ""),
        ("source_region", "Unknown"),
        ("source_region", "a" * 51),
        ("source_product", ""),
        ("source_product", "a" * 201),
        ("source_product", "Petrol\x00"),
        ("source_rows", ()),
        ("source_rows", (-1,)),
        ("source_rows", (15, 15)),
        ("source_rows", (16, 15)),
    ],
)
def test_invalid_fact_provenance(
    record: FuelPriceFactRecord,
    field_name: str,
    value: Any,
) -> None:
    invalid = replace(record, **{field_name: value})

    with pytest.raises(ValueError):
        validate_fuel_fact_record(invalid)


# Batch generation


def test_generate_fact_records(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    records = generate_fuel_fact_records(
        observations,
        lookup,
    )

    assert len(records) == 3
    assert sum(not row.is_missing for row in records) == 2
    assert sum(row.is_missing for row in records) == 1

    assert [row.business_key for row in records] == [
        (202005, 101),
        (202005, 102),
        (202006, 101),
    ]


def test_generation_order_independence(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    assert generate_fuel_fact_records(
        observations,
        lookup,
    ) == generate_fuel_fact_records(
        reversed(observations),
        lookup,
    )


def test_generation_accepts_iterators(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    assert len(generate_fuel_fact_records(iter(observations), lookup)) == 3


def test_empty_fact_generation(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        generate_fuel_fact_records([], lookup)


def test_duplicate_fact_generation(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="Duplicate fuel fact business key"):
        generate_fuel_fact_records(
            [observation, observation],
            lookup,
        )


def test_duplicate_fact_with_different_price(
    record: FuelPriceFactRecord,
) -> None:
    alternative = replace(
        record,
        raw_price="1300",
        price_cents_per_litre=Decimal("1300"),
        price_zar_per_litre=Decimal("13"),
    )

    with pytest.raises(ValueError, match="Duplicate fuel fact business key"):
        validate_fuel_fact_records([record, alternative])


def test_empty_fact_validation() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_fuel_fact_records([])


# Silver reconciliation


def test_successful_fact_reconciliation(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    records = generate_fuel_fact_records(observations, lookup)

    report = reconcile_fuel_fact_records(
        observations,
        records,
        lookup,
    )

    assert report.silver_records == 3
    assert report.fact_records == 3
    assert report.available_prices == 2
    assert report.missing_prices == 1
    assert report.unique_business_keys == 3
    assert report.passed is True

    enforce_fuel_fact_reconciliation(report)


def test_reconciliation_order_independence(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    records = generate_fuel_fact_records(observations, lookup)

    report = reconcile_fuel_fact_records(
        reversed(observations),
        reversed(records),
        lookup,
    )

    assert report.passed is True


def test_reconciliation_missing_fact(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    records = generate_fuel_fact_records(observations, lookup)

    with pytest.raises(ValueError, match="do not match Silver"):
        reconcile_fuel_fact_records(
            observations,
            records[:-1],
            lookup,
        )


def test_reconciliation_duplicate_fact(
    observations: list[dict[str, Any]],
    lookup: DimensionKeyLookup,
) -> None:
    records = generate_fuel_fact_records(observations, lookup)

    with pytest.raises(ValueError, match="Duplicate fuel fact"):
        reconcile_fuel_fact_records(
            observations,
            [*records, records[0]],
            lookup,
        )


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("source_key", 2000),
        ("fuel_series_key", 999),
        ("date_key", 202007),
        ("source_page", 2),
        ("source_table", 2),
        ("source_rows", (99,)),
        ("source_column", 2),
        ("source_product", "Different product"),
        ("raw_price", "1202.000"),
    ],
)
def test_reconciliation_detects_modified_fact(
    observation: dict[str, Any],
    record: FuelPriceFactRecord,
    lookup: DimensionKeyLookup,
    field_name: str,
    value: Any,
) -> None:
    modified = replace(record, **{field_name: value})

    with pytest.raises(ValueError, match="do not match Silver"):
        reconcile_fuel_fact_records(
            [observation],
            [modified],
            lookup,
        )


def test_reconciliation_detects_changed_price(
    observation: dict[str, Any],
    record: FuelPriceFactRecord,
    lookup: DimensionKeyLookup,
) -> None:
    modified = replace(
        record,
        raw_price="1300",
        price_cents_per_litre=Decimal("1300"),
        price_zar_per_litre=Decimal("13"),
    )

    with pytest.raises(ValueError, match="do not match Silver"):
        reconcile_fuel_fact_records(
            [observation],
            [modified],
            lookup,
        )


def test_reconciliation_empty_input(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        reconcile_fuel_fact_records([], [], lookup)


# Reconciliation report integrity


@pytest.fixture
def report() -> FuelFactReconciliationReport:
    return FuelFactReconciliationReport(
        silver_records=1008,
        fact_records=1008,
        available_prices=994,
        missing_prices=14,
        unique_business_keys=1008,
    )


def test_valid_report(
    report: FuelFactReconciliationReport,
) -> None:
    assert report.passed is True


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("silver_records", 0),
        ("silver_records", -1),
        ("silver_records", 1009),
        ("fact_records", 1007),
        ("unique_business_keys", 1007),
        ("available_prices", -1),
        ("available_prices", 993),
        ("missing_prices", -1),
        ("missing_prices", 15),
    ],
)
def test_invalid_report_integrity(
    report: FuelFactReconciliationReport,
    field_name: str,
    value: int,
) -> None:
    invalid = replace(report, **{field_name: value})

    assert invalid.passed is False


def test_enforce_valid_report(
    report: FuelFactReconciliationReport,
) -> None:
    enforce_fuel_fact_reconciliation(report)


def test_enforce_invalid_report(
    report: FuelFactReconciliationReport,
) -> None:
    invalid = replace(report, fact_records=1007)

    with pytest.raises(ValueError, match="Fuel fact reconciliation failed"):
        enforce_fuel_fact_reconciliation(invalid)
