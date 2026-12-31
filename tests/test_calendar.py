from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime
from typing import Any

import pytest

from za_fuel_pipeline.database.calendar import (
    MAX_YEAR,
    MIN_YEAR,
    MONTH_NAMES,
    DateDimensionRecord,
    build_date_record,
    calculate_half_year,
    calculate_quarter,
    create_date_key,
    generate_date_dimension,
    generate_monthly_dates,
    next_month,
    validate_calendar_date,
    validate_date_dimension,
    validate_date_record,
)
from za_fuel_pipeline.database.schema import dim_date


@pytest.fixture
def february_record() -> DateDimensionRecord:
    return build_date_record(date(2024, 2, 1))


# Calendar configuration


def test_supported_year_range() -> None:
    assert MIN_YEAR == 1900
    assert MAX_YEAR == 2100


def test_month_names() -> None:
    assert MONTH_NAMES == (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    )


# Calendar date validation


@pytest.mark.parametrize(
    "value",
    [
        date(1900, 1, 1),
        date(2000, 2, 1),
        date(2024, 2, 1),
        date(2026, 11, 1),
        date(2100, 12, 1),
    ],
)
def test_valid_calendar_dates(value: date) -> None:
    validate_calendar_date(value)


@pytest.mark.parametrize(
    "value",
    [
        date(1899, 12, 1),
        date(2101, 1, 1),
        date(1, 1, 1),
        date(9999, 1, 1),
    ],
)
def test_unsupported_years(value: date) -> None:
    with pytest.raises(ValueError, match="Calendar year"):
        validate_calendar_date(value)


@pytest.mark.parametrize(
    "value",
    [
        date(2024, 1, 2),
        date(2024, 2, 29),
        date(2026, 12, 31),
    ],
)
def test_non_month_start_dates(value: date) -> None:
    with pytest.raises(ValueError, match="first day"):
        validate_calendar_date(value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "2024-01-01",
        20240101,
        True,
        datetime(2024, 1, 1),
    ],
)
def test_invalid_calendar_date_types(value: Any) -> None:
    with pytest.raises(TypeError, match="must be a date"):
        validate_calendar_date(value)


# Date key generation


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(1900, 1, 1), 190001),
        (date(2008, 1, 1), 200801),
        (date(2024, 2, 1), 202402),
        (date(2026, 11, 1), 202611),
        (date(2100, 12, 1), 210012),
    ],
)
def test_date_key_generation(
    value: date,
    expected: int,
) -> None:
    assert create_date_key(value) == expected


def test_date_key_rejects_invalid_date() -> None:
    with pytest.raises(ValueError, match="first day"):
        create_date_key(date(2024, 1, 15))


# Calendar classifications


@pytest.mark.parametrize(
    ("month", "expected"),
    [
        (1, 1),
        (2, 1),
        (3, 1),
        (4, 2),
        (5, 2),
        (6, 2),
        (7, 3),
        (8, 3),
        (9, 3),
        (10, 4),
        (11, 4),
        (12, 4),
    ],
)
def test_calculate_quarter(
    month: int,
    expected: int,
) -> None:
    assert calculate_quarter(month) == expected


@pytest.mark.parametrize(
    "month",
    [-1, 0, 13, 100, True, 1.0, "1", None],
)
def test_invalid_quarter_month(month: Any) -> None:
    with pytest.raises(ValueError, match="Month must"):
        calculate_quarter(month)


@pytest.mark.parametrize("month", range(1, 13))
def test_calculate_half_year(month: int) -> None:
    expected = 1 if month <= 6 else 2

    assert calculate_half_year(month) == expected


@pytest.mark.parametrize(
    "month",
    [-1, 0, 13, 100, True, 1.0, "1", None],
)
def test_invalid_half_year_month(month: Any) -> None:
    with pytest.raises(ValueError, match="Month must"):
        calculate_half_year(month)


# Date dimension records


def test_complete_date_record(
    february_record: DateDimensionRecord,
) -> None:
    assert february_record.to_dict() == {
        "date_key": 202402,
        "calendar_date": date(2024, 2, 1),
        "year": 2024,
        "month": 2,
        "month_name": "February",
        "month_abbreviation": "Feb",
        "quarter": 1,
        "quarter_label": "Q1",
        "half_year": 1,
        "year_month": "2024-02",
        "year_quarter": "2024-Q1",
        "days_in_month": 29,
        "is_leap_year": True,
    }


def test_record_is_immutable(
    february_record: DateDimensionRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        february_record.year = 2025  # type: ignore[misc]


def test_record_dictionary_is_independent(
    february_record: DateDimensionRecord,
) -> None:
    values = february_record.to_dict()
    values["year"] = 2025

    assert february_record.year == 2024


def test_record_matches_database_schema(
    february_record: DateDimensionRecord,
) -> None:
    assert set(february_record.to_dict()) == set(dim_date.columns.keys())


@pytest.mark.parametrize(
    ("month", "expected_name", "expected_days"),
    [
        (1, "January", 31),
        (2, "February", 28),
        (3, "March", 31),
        (4, "April", 30),
        (5, "May", 31),
        (6, "June", 30),
        (7, "July", 31),
        (8, "August", 31),
        (9, "September", 30),
        (10, "October", 31),
        (11, "November", 30),
        (12, "December", 31),
    ],
)
def test_month_attributes(
    month: int,
    expected_name: str,
    expected_days: int,
) -> None:
    record = build_date_record(date(2025, month, 1))

    assert record.month_name == expected_name
    assert record.month_abbreviation == expected_name[:3]
    assert record.days_in_month == expected_days


@pytest.mark.parametrize(
    ("year", "expected_days", "expected_leap"),
    [
        (1900, 28, False),
        (1996, 29, True),
        (2000, 29, True),
        (2023, 28, False),
        (2024, 29, True),
        (2025, 28, False),
        (2028, 29, True),
        (2100, 28, False),
    ],
)
def test_leap_year_rules(
    year: int,
    expected_days: int,
    expected_leap: bool,
) -> None:
    record = build_date_record(date(year, 2, 1))

    assert record.days_in_month == expected_days
    assert record.is_leap_year is expected_leap


def test_leap_year_attribute_applies_to_all_months() -> None:
    records = generate_date_dimension(
        date(2024, 1, 1),
        date(2024, 12, 1),
    )

    assert all(record.is_leap_year for record in records)


# Monthly transitions


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(2024, 1, 1), date(2024, 2, 1)),
        (date(2024, 2, 1), date(2024, 3, 1)),
        (date(2024, 11, 1), date(2024, 12, 1)),
        (date(2024, 12, 1), date(2025, 1, 1)),
        (date(1999, 12, 1), date(2000, 1, 1)),
        (date(2100, 11, 1), date(2100, 12, 1)),
    ],
)
def test_next_month(
    value: date,
    expected: date,
) -> None:
    assert next_month(value) == expected


def test_next_month_exceeds_supported_range() -> None:
    with pytest.raises(ValueError, match="exceeds"):
        next_month(date(2100, 12, 1))


def test_next_month_rejects_invalid_date() -> None:
    with pytest.raises(ValueError, match="first day"):
        next_month(date(2024, 1, 15))


# Monthly range generation


def test_single_month_range() -> None:
    value = date(2024, 1, 1)

    assert generate_monthly_dates(value, value) == [value]


def test_inclusive_monthly_range() -> None:
    assert generate_monthly_dates(
        date(2024, 1, 1),
        date(2024, 3, 1),
    ) == [
        date(2024, 1, 1),
        date(2024, 2, 1),
        date(2024, 3, 1),
    ]


def test_range_crosses_year_boundary() -> None:
    assert generate_monthly_dates(
        date(2024, 11, 1),
        date(2025, 2, 1),
    ) == [
        date(2024, 11, 1),
        date(2024, 12, 1),
        date(2025, 1, 1),
        date(2025, 2, 1),
    ]


def test_reversed_range_is_rejected() -> None:
    with pytest.raises(ValueError, match="Start date"):
        generate_monthly_dates(
            date(2025, 1, 1),
            date(2024, 1, 1),
        )


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2024, 1, 2), date(2024, 2, 1)),
        (date(2024, 1, 1), date(2024, 2, 2)),
        (date(1899, 1, 1), date(2024, 1, 1)),
        (date(2024, 1, 1), date(2101, 1, 1)),
    ],
)
def test_invalid_range_boundaries(
    start: date,
    end: date,
) -> None:
    with pytest.raises(ValueError):
        generate_monthly_dates(start, end)


def test_historical_date_dimension() -> None:
    records = generate_date_dimension(
        date(2008, 1, 1),
        date(2026, 11, 1),
    )

    assert len(records) == 227
    assert records[0].date_key == 200801
    assert records[-1].date_key == 202611

    assert len({record.date_key for record in records}) == 227

    validate_date_dimension(records)


def test_full_supported_date_dimension() -> None:
    records = generate_date_dimension(
        date(1900, 1, 1),
        date(2100, 12, 1),
    )

    assert len(records) == 2412
    assert records[0].date_key == 190001
    assert records[-1].date_key == 210012

    validate_date_dimension(records)


def test_generation_is_deterministic() -> None:
    start = date(2024, 1, 1)
    end = date(2024, 12, 1)

    assert generate_date_dimension(start, end) == generate_date_dimension(start, end)


# Record validation


def test_valid_date_record(
    february_record: DateDimensionRecord,
) -> None:
    validate_date_record(february_record)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("date_key", 202403),
        ("calendar_date", date(2024, 3, 1)),
        ("year", 2025),
        ("month", 3),
        ("month_name", "March"),
        ("month_abbreviation", "Mar"),
        ("quarter", 2),
        ("quarter_label", "Q2"),
        ("half_year", 2),
        ("year_month", "2024-03"),
        ("year_quarter", "2024-Q2"),
        ("days_in_month", 28),
        ("is_leap_year", False),
    ],
)
def test_inconsistent_record_attributes(
    february_record: DateDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid_record = replace(
        february_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError, match="Inconsistent"):
        validate_date_record(invalid_record)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("date_key", 202402.0),
        ("year", 2024.0),
        ("month", 2.0),
        ("quarter", True),
        ("half_year", True),
        ("is_leap_year", 1),
    ],
)
def test_incorrect_record_attribute_types(
    february_record: DateDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid_record = replace(
        february_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError, match="Inconsistent"):
        validate_date_record(invalid_record)


# Complete dimension validation


def test_empty_dimension_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_date_dimension([])


def test_single_record_dimension(
    february_record: DateDimensionRecord,
) -> None:
    validate_date_dimension([february_record])


def test_duplicate_date_keys_are_rejected(
    february_record: DateDimensionRecord,
) -> None:
    with pytest.raises(ValueError, match="Duplicate date key"):
        validate_date_dimension([february_record, february_record])


def test_unordered_records_are_rejected() -> None:
    records = [
        build_date_record(date(2024, 3, 1)),
        build_date_record(date(2024, 2, 1)),
    ]

    with pytest.raises(ValueError, match="chronologically"):
        validate_date_dimension(records)


def test_missing_month_is_rejected() -> None:
    records = [
        build_date_record(date(2024, 1, 1)),
        build_date_record(date(2024, 3, 1)),
    ]

    with pytest.raises(ValueError, match="missing monthly"):
        validate_date_dimension(records)


def test_invalid_record_in_dimension_is_rejected(
    february_record: DateDimensionRecord,
) -> None:
    records = [
        build_date_record(date(2024, 1, 1)),
        replace(february_record, days_in_month=28),
    ]

    with pytest.raises(ValueError, match="days_in_month"):
        validate_date_dimension(records)


def test_dimension_crossing_year_boundary() -> None:
    records = generate_date_dimension(
        date(2024, 11, 1),
        date(2025, 2, 1),
    )

    validate_date_dimension(records)
