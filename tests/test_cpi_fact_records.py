from dataclasses import FrozenInstanceError, fields, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.database.cpi_fact_records import (
    CpiFactReconciliationReport,
    CpiObservationFactRecord,
    build_cpi_fact_record,
    enforce_cpi_fact_reconciliation,
    generate_cpi_fact_records,
    reconcile_cpi_fact_records,
    resolve_fact_date,
    validate_cpi_decimal,
    validate_cpi_fact_record,
    validate_cpi_fact_records,
    validate_index_value,
    validate_inflation_rate,
    validate_optional_source_text,
    validate_raw_index,
    validate_required_source_text,
)
from za_fuel_pipeline.database.dimension_keys import (
    DimensionKeyLookup,
    build_dimension_key_lookup,
)
from za_fuel_pipeline.database.schema import (
    fact_cpi_observations,
)

DATASET_ID = "cpi_history_202611"
CHECKSUM = "a" * 64


@pytest.fixture
def lookup() -> DimensionKeyLookup:
    return build_dimension_key_lookup(
        date_rows=[
            {
                "calendar_date": date(2026, 10, 1),
                "date_key": 202610,
            },
            {
                "calendar_date": date(2026, 11, 1),
                "date_key": 202611,
            },
        ],
        series_rows=[
            {
                "series_id": "headline_cpi",
                "cpi_series_key": 201,
            },
            {
                "series_id": "fuel",
                "cpi_series_key": 202,
            },
        ],
        source_rows=[
            {
                "dataset_id": DATASET_ID,
                "source_sha256": CHECKSUM,
                "source_key": 2001,
            },
            {
                "dataset_id": DATASET_ID,
                "source_sha256": "b" * 64,
                "source_key": 2002,
            },
        ],
        series_key_column="cpi_series_key",
    )


@pytest.fixture
def observation() -> dict[str, Any]:
    return {
        "observation_date": date(2026, 11, 1),
        "year": 2026,
        "month": 11,
        "series_id": "headline_cpi",
        "source_dataset_id": DATASET_ID,
        "source_sha256": CHECKSUM,
        "raw_index_value": "109.0",
        "index_value": Decimal("109.000000"),
        "mom_inflation_pct": Decimal("0.0918"),
        "yoy_inflation_pct": Decimal("5.4159"),
        "is_missing": False,
        "source_description": "",
        "source_detail": None,
        "source_start_period": "2008 01",
        "source_workbook": "cpi_history.xlsx",
        "source_worksheet": "Excel table from 2008",
        "source_row": 14,
        "source_period_header": "MO112026",
    }


@pytest.fixture
def record(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> CpiObservationFactRecord:
    return build_cpi_fact_record(
        observation,
        lookup,
    )


@pytest.fixture
def missing_record(
    record: CpiObservationFactRecord,
) -> CpiObservationFactRecord:
    return replace(
        record,
        raw_index_value=None,
        index_value=None,
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=True,
    )


@pytest.fixture
def report() -> CpiFactReconciliationReport:
    return CpiFactReconciliationReport(
        silver_records=10,
        fact_records=10,
        available_indices=9,
        missing_indices=1,
        available_mom_rates=8,
        available_yoy_rates=7,
        unique_business_keys=10,
    )


# Numeric validation


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0.000001"),
        Decimal("0.1"),
        Decimal("32.4"),
        Decimal("100"),
        Decimal("109.000000"),
        Decimal("999999999999.999999"),
    ],
)
def test_valid_indices(value: Decimal) -> None:
    assert validate_index_value(value) == value


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        100,
        100.0,
        "100",
        [],
        {},
        Decimal("0"),
        Decimal("-1"),
        Decimal("-0.000001"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("0.0000001"),
        Decimal("1000000000000"),
    ],
)
def test_invalid_indices(value: Any) -> None:
    with pytest.raises(ValueError):
        validate_index_value(value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        Decimal("0"),
        Decimal("-0"),
        Decimal("5.4159"),
        Decimal("-0.6224"),
        Decimal("-99.9999999999"),
        Decimal("0.0000000001"),
        Decimal("-0.0000000001"),
        Decimal("99999999999999.9999999999"),
    ],
)
@pytest.mark.parametrize(
    "field_name",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
def test_valid_inflation_rates(
    value: Decimal | None,
    field_name: str,
) -> None:
    assert (
        validate_inflation_rate(
            value,
            field_name,
        )
        == value
    )


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        0,
        1.5,
        "5.4",
        [],
        {},
        Decimal("-100"),
        Decimal("-100.0001"),
        Decimal("-101"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("0.00000000001"),
        Decimal("100000000000000"),
        Decimal("-100000000000000"),
    ],
)
@pytest.mark.parametrize(
    "field_name",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
def test_invalid_inflation_rates(
    value: Any,
    field_name: str,
) -> None:
    with pytest.raises(ValueError):
        validate_inflation_rate(
            value,
            field_name,
        )


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("100", "must be a Decimal"),
        (Decimal("NaN"), "must be finite"),
        (Decimal("0"), "must be positive"),
        (
            Decimal("1000000000000"),
            "exceeds database precision",
        ),
        (
            Decimal("100.0000001"),
            "exceeds database scale",
        ),
    ],
)
def test_decimal_validation_messages(
    value: Any,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        validate_cpi_decimal(
            value,
            "index_value",
            18,
            6,
            positive_only=True,
        )


def test_numeric_validation_preserves_value() -> None:
    value = Decimal("109.000000")

    assert validate_index_value(value) is value


# Raw index validation


@pytest.mark.parametrize(
    "raw_value",
    [
        "109",
        "109.0",
        "109.000000",
        " 109.0 ",
        "1.09E+2",
    ],
)
def test_valid_raw_index(raw_value: str) -> None:
    validate_raw_index(
        raw_value,
        Decimal("109"),
    )


@pytest.mark.parametrize(
    "raw_value",
    [
        None,
        109,
        109.0,
        True,
        "",
        " ",
        "\x00",
        "109\x00",
        "invalid",
        "NaN",
        "Infinity",
        "-Infinity",
        "108.9",
        "110",
    ],
)
def test_invalid_raw_index(raw_value: Any) -> None:
    with pytest.raises(ValueError):
        validate_raw_index(
            raw_value,
            Decimal("109"),
        )


# Source metadata validation


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        " ",
        "Original description",
        "  Preserve whitespace  ",
        "Source\nmetadata",
    ],
)
def test_optional_source_text(
    value: str | None,
) -> None:
    validate_optional_source_text(
        value,
        "source_description",
    )


@pytest.mark.parametrize(
    "value",
    [123, True, [], {}, "\x00", "text\x00"],
)
def test_invalid_optional_source_text(
    value: Any,
) -> None:
    with pytest.raises(ValueError):
        validate_optional_source_text(
            value,
            "source_description",
        )


@pytest.mark.parametrize(
    ("value", "maximum"),
    [
        ("2008 01", 20),
        ("workbook.xlsx", 255),
        ("Excel table from 2008", 100),
        ("MO112026", 8),
        ("a" * 20, 20),
    ],
)
def test_required_source_text(
    value: str,
    maximum: int,
) -> None:
    assert (
        validate_required_source_text(
            value,
            "source_field",
            maximum,
        )
        == value
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        123,
        "",
        " ",
        " leading",
        "trailing ",
        "text\x00",
        "a" * 21,
    ],
)
def test_invalid_required_source_text(
    value: Any,
) -> None:
    with pytest.raises(ValueError):
        validate_required_source_text(
            value,
            "source_field",
            20,
        )


# Date key validation


@pytest.mark.parametrize(
    ("date_key", "expected"),
    [
        (190001, date(1900, 1, 1)),
        (200801, date(2008, 1, 1)),
        (202402, date(2024, 2, 1)),
        (202611, date(2026, 11, 1)),
        (210012, date(2100, 12, 1)),
    ],
)
def test_resolve_fact_date(
    date_key: int,
    expected: date,
) -> None:
    assert resolve_fact_date(date_key) == expected


@pytest.mark.parametrize(
    "date_key",
    [
        None,
        True,
        False,
        "202611",
        202611.0,
        0,
        -1,
        189912,
        210101,
        202600,
        202613,
        202699,
        2147483648,
    ],
)
def test_invalid_fact_date(date_key: Any) -> None:
    with pytest.raises(ValueError):
        resolve_fact_date(date_key)


# Fact construction


def test_build_fact_record(
    record: CpiObservationFactRecord,
) -> None:
    assert record.date_key == 202611
    assert record.cpi_series_key == 201
    assert record.source_key == 2001
    assert record.index_value == Decimal("109.000000")
    assert record.mom_inflation_pct == Decimal("0.0918")
    assert record.yoy_inflation_pct == Decimal("5.4159")
    assert record.is_missing is False


def test_fact_business_key(
    record: CpiObservationFactRecord,
) -> None:
    assert record.business_key == (202611, 201)


def test_fact_is_immutable(
    record: CpiObservationFactRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        record.date_key = 202610  # type: ignore[misc]


def test_fact_schema_compatibility() -> None:
    record_fields = {field.name for field in fields(CpiObservationFactRecord)}

    table_fields = set(fact_cpi_observations.columns.keys()) - {
        "cpi_observation_key",
        "created_at",
        "updated_at",
    }

    assert len(record_fields) == 15
    assert record_fields == table_fields


def test_fact_to_dict(
    record: CpiObservationFactRecord,
) -> None:
    result = record.to_dict()

    assert len(result) == 15
    assert result["date_key"] == 202611
    assert result["index_value"] == Decimal("109")
    assert "cpi_observation_key" not in result
    assert "created_at" not in result
    assert "updated_at" not in result


def test_fact_dictionary_is_independent(
    record: CpiObservationFactRecord,
) -> None:
    result = record.to_dict()
    result["date_key"] = 202610

    assert record.date_key == 202611


def test_source_metadata_preserved(
    record: CpiObservationFactRecord,
    observation: dict[str, Any],
) -> None:
    for field_name in [
        "source_description",
        "source_detail",
        "source_start_period",
        "source_workbook",
        "source_worksheet",
        "source_row",
        "source_period_header",
        "raw_index_value",
    ]:
        assert getattr(record, field_name) == (observation[field_name])


def test_source_version_resolution(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    original = build_cpi_fact_record(
        observation,
        lookup,
    )

    revised = build_cpi_fact_record(
        {
            **observation,
            "source_sha256": "b" * 64,
        },
        lookup,
    )

    assert original.source_key == 2001
    assert revised.source_key == 2002
    assert original.business_key == revised.business_key


@pytest.mark.parametrize(
    "value",
    [
        None,
        "2026-11-01",
        datetime(2026, 11, 1),
        date(2026, 11, 2),
        date(1899, 1, 1),
    ],
)
def test_invalid_observation_date(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    value: Any,
) -> None:
    observation["observation_date"] = value

    with pytest.raises(ValueError):
        build_cpi_fact_record(
            observation,
            lookup,
        )


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("year", 2025),
        ("year", "2026"),
        ("year", True),
        ("year", None),
        ("month", 10),
        ("month", "11"),
        ("month", True),
        ("month", None),
    ],
)
def test_inconsistent_date_metadata(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    field_name: str,
    value: Any,
) -> None:
    observation[field_name] = value

    with pytest.raises(
        ValueError,
        match="date metadata is inconsistent",
    ):
        build_cpi_fact_record(
            observation,
            lookup,
        )


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("series_id", None),
        ("series_id", ""),
        ("series_id", "unknown_series"),
        ("source_dataset_id", None),
        ("source_dataset_id", ""),
        ("source_dataset_id", "unknown_dataset"),
        ("source_sha256", None),
        ("source_sha256", ""),
        ("source_sha256", "c" * 64),
    ],
)
def test_invalid_dimension_references(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    field_name: str,
    value: Any,
) -> None:
    observation[field_name] = value

    with pytest.raises(ValueError):
        build_cpi_fact_record(
            observation,
            lookup,
        )


def test_unknown_date_dimension(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    observation.update(
        observation_date=date(2026, 9, 1),
        year=2026,
        month=9,
        source_period_header="MO092026",
    )

    with pytest.raises(ValueError):
        build_cpi_fact_record(
            observation,
            lookup,
        )


def test_inconsistent_resolved_date_key(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    invalid_lookup = DimensionKeyLookup(
        date_keys={
            date(2026, 11, 1): 202610,
        },
        series_keys=lookup.series_keys,
        source_keys=lookup.source_keys,
    )

    with pytest.raises(
        ValueError,
        match="Resolved date key is inconsistent",
    ):
        build_cpi_fact_record(
            observation,
            invalid_lookup,
        )


# Individual fact validation


def test_valid_fact(
    record: CpiObservationFactRecord,
) -> None:
    validate_cpi_fact_record(record)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("date_key", 202600),
        ("date_key", 202613),
        ("date_key", True),
        ("cpi_series_key", 0),
        ("cpi_series_key", -1),
        ("cpi_series_key", True),
        ("cpi_series_key", 2147483648),
        ("source_key", 0),
        ("source_key", -1),
        ("source_key", True),
        ("source_key", 9223372036854775808),
        ("is_missing", 0),
        ("is_missing", 1),
        ("is_missing", "False"),
        ("is_missing", None),
        ("index_value", None),
        ("index_value", Decimal("0")),
        ("index_value", Decimal("-1")),
        ("index_value", Decimal("NaN")),
        ("raw_index_value", None),
        ("raw_index_value", ""),
        ("raw_index_value", "invalid"),
        ("raw_index_value", "108"),
        ("mom_inflation_pct", Decimal("-100")),
        ("yoy_inflation_pct", Decimal("-100")),
        ("mom_inflation_pct", Decimal("NaN")),
        ("yoy_inflation_pct", Decimal("Infinity")),
        ("source_description", 123),
        ("source_description", "\x00"),
        ("source_detail", 123),
        ("source_detail", "\x00"),
        ("source_start_period", ""),
        ("source_start_period", "a" * 21),
        ("source_workbook", ""),
        ("source_workbook", "a" * 256),
        ("source_worksheet", ""),
        ("source_worksheet", "a" * 101),
        ("source_row", 0),
        ("source_row", 1),
        ("source_row", -1),
        ("source_row", True),
        ("source_row", 2147483648),
        ("source_period_header", ""),
        ("source_period_header", "MO102026"),
        ("source_period_header", "MO132026"),
        ("source_period_header", "MO112026X"),
    ],
)
def test_invalid_fact_fields(
    record: CpiObservationFactRecord,
    field_name: str,
    value: Any,
) -> None:
    changes: dict[str, Any] = {
        field_name: value,
    }

    invalid = replace(
        record,
        **changes,
    )

    with pytest.raises(ValueError):
        validate_cpi_fact_record(invalid)


@pytest.mark.parametrize(
    "rate",
    [
        Decimal("-5.4"),
        Decimal("0"),
        Decimal("10.5"),
        None,
    ],
)
def test_signed_and_nullable_fact_rates(
    record: CpiObservationFactRecord,
    rate: Decimal | None,
) -> None:
    modified = replace(
        record,
        mom_inflation_pct=rate,
        yoy_inflation_pct=rate,
    )

    validate_cpi_fact_record(modified)


def test_valid_missing_fact(
    missing_record: CpiObservationFactRecord,
) -> None:
    validate_cpi_fact_record(missing_record)

    assert missing_record.is_missing
    assert missing_record.index_value is None
    assert missing_record.raw_index_value is None
    assert missing_record.mom_inflation_pct is None
    assert missing_record.yoy_inflation_pct is None


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("raw_index_value", "109"),
        ("index_value", Decimal("109")),
        ("mom_inflation_pct", Decimal("0")),
        ("yoy_inflation_pct", Decimal("0")),
    ],
)
def test_missing_fact_rejects_values(
    missing_record: CpiObservationFactRecord,
    field_name: str,
    value: Any,
) -> None:
    changes: dict[str, Any] = {
        field_name: value,
    }

    invalid = replace(
        missing_record,
        **changes,
    )

    with pytest.raises(
        ValueError,
        match="Missing CPI observation",
    ):
        validate_cpi_fact_record(invalid)


def test_available_fact_without_baseline_rates(
    record: CpiObservationFactRecord,
) -> None:
    modified = replace(
        record,
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
    )

    validate_cpi_fact_record(modified)


# Batch generation and validation


def test_empty_fact_records() -> None:
    with pytest.raises(
        ValueError,
        match="must not be empty",
    ):
        validate_cpi_fact_records([])


def test_duplicate_fact_records(
    record: CpiObservationFactRecord,
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate CPI fact business key",
    ):
        validate_cpi_fact_records([record, record])


def test_duplicate_key_across_source_versions(
    record: CpiObservationFactRecord,
) -> None:
    revised = replace(
        record,
        source_key=2002,
    )

    with pytest.raises(
        ValueError,
        match="Duplicate CPI fact business key",
    ):
        validate_cpi_fact_records([record, revised])


def test_unique_series_same_month(
    record: CpiObservationFactRecord,
) -> None:
    other = replace(
        record,
        cpi_series_key=202,
    )

    validate_cpi_fact_records([record, other])


def test_generate_empty_observations(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError):
        generate_cpi_fact_records(
            [],
            lookup,
        )


def test_generate_single_observation(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    assert generate_cpi_fact_records(
        [observation],
        lookup,
    ) == [record]


def test_generate_from_iterator(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    assert generate_cpi_fact_records(
        iter([observation]),
        lookup,
    ) == [record]


def test_generate_duplicate_observations(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError):
        generate_cpi_fact_records(
            [observation, observation],
            lookup,
        )


def test_generate_deterministic_order(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    earlier = {
        **observation,
        "observation_date": date(2026, 10, 1),
        "month": 10,
        "source_period_header": "MO102026",
    }

    other_series = {
        **observation,
        "series_id": "fuel",
    }

    observations = [
        other_series,
        observation,
        earlier,
    ]

    records = generate_cpi_fact_records(
        observations,
        lookup,
    )

    assert [record.business_key for record in records] == [
        (202610, 201),
        (202611, 201),
        (202611, 202),
    ]

    assert records == generate_cpi_fact_records(
        reversed(observations),
        lookup,
    )


def test_generation_does_not_modify_input(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    original = observation.copy()

    generate_cpi_fact_records(
        [observation],
        lookup,
    )

    assert observation == original


# Reconciliation


def test_successful_reconciliation(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    result = reconcile_cpi_fact_records(
        [observation],
        [record],
        lookup,
    )

    assert result.silver_records == 1
    assert result.fact_records == 1
    assert result.available_indices == 1
    assert result.missing_indices == 0
    assert result.available_mom_rates == 1
    assert result.available_yoy_rates == 1
    assert result.unique_business_keys == 1
    assert result.passed

    enforce_cpi_fact_reconciliation(result)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("source_key", 9999),
        ("cpi_series_key", 9999),
        ("source_row", 99),
        ("source_workbook", "different.xlsx"),
        ("source_worksheet", "Different sheet"),
        ("source_description", "Modified description"),
        ("source_detail", "Modified detail"),
        ("source_start_period", "2009 01"),
        ("mom_inflation_pct", None),
        ("yoy_inflation_pct", None),
        ("mom_inflation_pct", Decimal("1.5")),
        ("yoy_inflation_pct", Decimal("-1.5")),
        ("raw_index_value", "109.00"),
    ],
)
def test_reconciliation_detects_modified_facts(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
    field_name: str,
    value: Any,
) -> None:
    changes: dict[str, Any] = {
        field_name: value,
    }

    modified = replace(
        record,
        **changes,
    )

    with pytest.raises(
        ValueError,
        match="do not match Silver observations",
    ):
        reconcile_cpi_fact_records(
            [observation],
            [modified],
            lookup,
        )


def test_reconciliation_detects_changed_index(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    modified = replace(
        record,
        raw_index_value="110",
        index_value=Decimal("110"),
    )

    with pytest.raises(ValueError):
        reconcile_cpi_fact_records(
            [observation],
            [modified],
            lookup,
        )


def test_reconciliation_rejects_empty_facts(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError):
        reconcile_cpi_fact_records(
            [observation],
            [],
            lookup,
        )


def test_reconciliation_rejects_empty_silver(
    record: CpiObservationFactRecord,
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError):
        reconcile_cpi_fact_records(
            [],
            [record],
            lookup,
        )


def test_reconciliation_rejects_duplicate_facts(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    with pytest.raises(ValueError):
        reconcile_cpi_fact_records(
            [observation],
            [record, record],
            lookup,
        )


def test_reconciliation_missing_observation(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    missing_record: CpiObservationFactRecord,
) -> None:
    missing_observation = {
        **observation,
        "raw_index_value": None,
        "index_value": None,
        "mom_inflation_pct": None,
        "yoy_inflation_pct": None,
        "is_missing": True,
    }

    result = reconcile_cpi_fact_records(
        [missing_observation],
        [missing_record],
        lookup,
    )

    assert result.available_indices == 0
    assert result.missing_indices == 1
    assert result.available_mom_rates == 0
    assert result.available_yoy_rates == 0
    assert result.passed


def test_reconciliation_accepts_reordered_facts(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
) -> None:
    observations = [
        observation,
        {
            **observation,
            "series_id": "fuel",
        },
    ]

    records = generate_cpi_fact_records(
        observations,
        lookup,
    )

    result = reconcile_cpi_fact_records(
        observations,
        reversed(records),
        lookup,
    )

    assert result.fact_records == 2
    assert result.passed


def test_reconciliation_accepts_iterators(
    observation: dict[str, Any],
    lookup: DimensionKeyLookup,
    record: CpiObservationFactRecord,
) -> None:
    result = reconcile_cpi_fact_records(
        iter([observation]),
        iter([record]),
        lookup,
    )

    assert result.passed


# Reconciliation report validation


def test_valid_reconciliation_report(
    report: CpiFactReconciliationReport,
) -> None:
    assert report.passed


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("silver_records", 0),
        ("silver_records", -1),
        ("silver_records", 11),
        ("fact_records", 9),
        ("fact_records", 11),
        ("available_indices", -1),
        ("available_indices", 8),
        ("available_indices", 11),
        ("missing_indices", -1),
        ("missing_indices", 2),
        ("available_mom_rates", -1),
        ("available_mom_rates", 10),
        ("available_yoy_rates", -1),
        ("available_yoy_rates", 10),
        ("unique_business_keys", 9),
        ("unique_business_keys", 11),
    ],
)
def test_invalid_reconciliation_report(
    report: CpiFactReconciliationReport,
    field_name: str,
    value: int,
) -> None:
    invalid = replace(
        report,
        **{field_name: value},
    )

    assert not invalid.passed

    with pytest.raises(
        ValueError,
        match="CPI fact reconciliation failed",
    ):
        enforce_cpi_fact_reconciliation(invalid)


def test_report_with_all_missing_indices() -> None:
    result = CpiFactReconciliationReport(
        silver_records=10,
        fact_records=10,
        available_indices=0,
        missing_indices=10,
        available_mom_rates=0,
        available_yoy_rates=0,
        unique_business_keys=10,
    )

    assert result.passed


def test_report_with_all_available_indices() -> None:
    result = CpiFactReconciliationReport(
        silver_records=10,
        fact_records=10,
        available_indices=10,
        missing_indices=0,
        available_mom_rates=10,
        available_yoy_rates=10,
        unique_business_keys=10,
    )

    assert result.passed


def test_report_is_immutable(
    report: CpiFactReconciliationReport,
) -> None:
    with pytest.raises(FrozenInstanceError):
        report.fact_records = 0  # type: ignore[misc]


def test_enforce_successful_report(
    report: CpiFactReconciliationReport,
) -> None:
    enforce_cpi_fact_reconciliation(report)
