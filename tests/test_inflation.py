from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.inflation import (
    build_observation_lookup,
    calculate_inflation,
    calculate_inflation_rate,
    calculate_period_inflation,
    shift_months,
    validate_comparison,
    validate_decimal_places,
    validate_index_value,
    validate_observation,
)


def create_observation(
    year: int = 2024,
    month: int = 1,
    index: str | None = "100",
    series_id: str = "headline_cpi",
) -> CpiObservation:
    """Create a synthetic CPI observation."""

    return CpiObservation(
        observation_date=date(year, month, 1),
        year=year,
        month=month,
        series_id=series_id,
        series_name=series_id,
        series_group="headline",
        source_series_id=("CPS00000" if series_id == "headline_cpi" else "CPS07221"),
        source_category=("CPI Headline" if series_id == "headline_cpi" else "Fuel"),
        source_description="",
        source_detail=None,
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        source_start_period="2008 01",
        raw_index_value=index,
        index_value=(Decimal(index) if index is not None else None),
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=index is None,
        source_dataset_id="cpi_history_test",
        source_file="cpi_history_test.zip",
        source_url="https://www.statssa.gov.za/test.zip",
        source_sha256="a" * 64,
        source_workbook="CPI history.xlsx",
        source_worksheet="Excel table from 2008",
        source_row=14,
        source_period_header=f"MO{month:02d}{year}",
    )


@pytest.fixture
def observations() -> list[CpiObservation]:
    """Create 13 consecutive monthly observations."""

    records = [
        create_observation(
            year=2024,
            month=month,
            index=str(99 + month),
        )
        for month in range(1, 13)
    ]

    records.append(
        create_observation(
            year=2025,
            month=1,
            index="112",
        )
    )

    return records


# Rounding precision


@pytest.mark.parametrize(
    "decimal_places",
    [0, 1, 2, 4, 6, 10],
)
def test_valid_decimal_places(
    decimal_places: int,
) -> None:
    validate_decimal_places(decimal_places)


@pytest.mark.parametrize(
    "decimal_places",
    [-1, 11, 1.5, "4", True, False, None],
)
def test_invalid_decimal_places(
    decimal_places: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Decimal places must be an integer",
    ):
        validate_decimal_places(decimal_places)


# Calendar calculations


@pytest.mark.parametrize(
    ("period", "offset", "expected"),
    [
        (
            date(2025, 1, 1),
            -1,
            date(2024, 12, 1),
        ),
        (
            date(2025, 1, 1),
            -12,
            date(2024, 1, 1),
        ),
        (
            date(2024, 12, 1),
            1,
            date(2025, 1, 1),
        ),
        (
            date(2024, 2, 1),
            -1,
            date(2024, 1, 1),
        ),
        (
            date(2024, 1, 1),
            0,
            date(2024, 1, 1),
        ),
        (
            date(2024, 6, 1),
            24,
            date(2026, 6, 1),
        ),
        (
            date(2024, 6, 1),
            -24,
            date(2022, 6, 1),
        ),
    ],
)
def test_shift_months(
    period: date,
    offset: int,
    expected: date,
) -> None:
    assert shift_months(period, offset) == expected


def test_shift_invalid_observation_date() -> None:
    with pytest.raises(
        ValueError,
        match="first day of a month",
    ):
        shift_months(date(2024, 1, 15), -1)


@pytest.mark.parametrize(
    "offset",
    [1.5, "1", True, None],
)
def test_shift_invalid_offset(offset: Any) -> None:
    with pytest.raises(
        ValueError,
        match="Month offset must be an integer",
    ):
        shift_months(date(2024, 1, 1), offset)


# CPI index validation


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0.1"),
        Decimal("100"),
        Decimal("143.7"),
    ],
)
def test_valid_index(value: Decimal) -> None:
    validate_index_value(value)


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_invalid_decimal_index(
    value: Decimal,
) -> None:
    with pytest.raises(
        ValueError,
        match="finite and positive",
    ):
        validate_index_value(value)


@pytest.mark.parametrize(
    "value",
    [100, 100.0, "100", True, None],
)
def test_invalid_index_type(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="CPI index must be a Decimal",
    ):
        validate_index_value(value)


# Percentage calculations


@pytest.mark.parametrize(
    ("current", "previous", "expected"),
    [
        ("105", "100", "5.0000"),
        ("95", "100", "-5.0000"),
        ("100", "100", "0.0000"),
        ("42.2", "41.9", "0.7160"),
        ("45.3", "41.9", "8.1146"),
        ("200", "100", "100.0000"),
        ("50", "100", "-50.0000"),
        ("101", "100", "1.0000"),
    ],
)
def test_calculate_inflation_rate(
    current: str,
    previous: str,
    expected: str,
) -> None:
    result = calculate_inflation_rate(
        Decimal(current),
        Decimal(previous),
    )

    assert result == Decimal(expected)
    assert str(result) == expected


@pytest.mark.parametrize(
    ("precision", "expected"),
    [
        (0, "3"),
        (1, "3.5"),
        (2, "3.46"),
        (3, "3.456"),
        (4, "3.4560"),
        (6, "3.456000"),
        (10, "3.4560000000"),
    ],
)
def test_custom_rounding_precision(
    precision: int,
    expected: str,
) -> None:
    result = calculate_inflation_rate(
        Decimal("103.456"),
        Decimal("100"),
        decimal_places=precision,
    )

    assert str(result) == expected


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ("101.235", "1.24"),
        ("98.765", "-1.24"),
    ],
)
def test_round_half_up(
    current: str,
    expected: str,
) -> None:
    result = calculate_inflation_rate(
        Decimal(current),
        Decimal("100"),
        decimal_places=2,
    )

    assert result == Decimal(expected)


def test_negative_zero_normalised() -> None:
    result = calculate_inflation_rate(
        Decimal("99.99999"),
        Decimal("100"),
    )

    assert result == Decimal("0.0000")
    assert not result.is_signed()


@pytest.mark.parametrize(
    ("current", "previous"),
    [
        ("0", "100"),
        ("100", "0"),
        ("-100", "100"),
        ("100", "-100"),
        ("NaN", "100"),
        ("100", "Infinity"),
    ],
)
def test_invalid_calculation_indices(
    current: str,
    previous: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="finite and positive",
    ):
        calculate_inflation_rate(
            Decimal(current),
            Decimal(previous),
        )


# Observation validation


def test_valid_observation() -> None:
    validate_observation(create_observation())


def test_valid_missing_observation() -> None:
    validate_observation(create_observation(index=None))


def test_invalid_observation_day() -> None:
    record = replace(
        create_observation(),
        observation_date=date(2024, 1, 15),
    )

    with pytest.raises(
        ValueError,
        match="Invalid observation date",
    ):
        validate_observation(record)


def test_inconsistent_observation_year() -> None:
    record = replace(
        create_observation(),
        year=2025,
    )

    with pytest.raises(
        ValueError,
        match="Inconsistent observation period",
    ):
        validate_observation(record)


def test_inconsistent_observation_month() -> None:
    record = replace(
        create_observation(),
        month=2,
    )

    with pytest.raises(
        ValueError,
        match="Inconsistent observation period",
    ):
        validate_observation(record)


def test_missing_flag_with_available_index() -> None:
    record = replace(
        create_observation(),
        is_missing=True,
    )

    with pytest.raises(
        ValueError,
        match="Inconsistent missing index flag",
    ):
        validate_observation(record)


def test_available_flag_with_missing_index() -> None:
    record = replace(
        create_observation(index=None),
        is_missing=False,
    )

    with pytest.raises(
        ValueError,
        match="Inconsistent missing index flag",
    ):
        validate_observation(record)


def test_observation_with_invalid_index() -> None:
    record = create_observation(index="-100")

    with pytest.raises(
        ValueError,
        match="finite and positive",
    ):
        validate_observation(record)


# Historical comparison compatibility


def test_compatible_observations() -> None:
    previous = create_observation(month=1)
    current = create_observation(month=2)

    validate_comparison(current, previous)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("series_id", "fuel"),
        ("source_series_id", "UNKNOWN"),
        ("source_category", "All Items"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2025 = 100"),
        ("frequency", "annual"),
    ],
)
def test_incompatible_comparison(
    field: str,
    value: str,
) -> None:
    previous = create_observation(month=1)

    changes: dict[str, Any] = {
        field: value,
    }

    current = replace(
        create_observation(month=2),
        **changes,
    )

    with pytest.raises(
        ValueError,
        match=f"Incompatible CPI comparison.*{field}",
    ):
        validate_comparison(current, previous)


# Observation lookup


def test_build_observation_lookup(
    observations: list[CpiObservation],
) -> None:
    lookup = build_observation_lookup(observations)

    assert len(lookup) == 13

    for record in observations:
        assert lookup[record.primary_key] == record


def test_empty_observation_lookup() -> None:
    assert build_observation_lookup([]) == {}


def test_duplicate_observation_rejected() -> None:
    record = create_observation()

    with pytest.raises(
        ValueError,
        match="Duplicate CPI observation primary key",
    ):
        build_observation_lookup([record, record])


def test_same_date_different_series_allowed() -> None:
    records = [
        create_observation(),
        create_observation(series_id="fuel"),
    ]

    lookup = build_observation_lookup(records)

    assert len(lookup) == 2


# Individual period calculations


def test_calculate_period_inflation() -> None:
    previous = create_observation(
        month=1,
        index="100",
    )

    current = create_observation(
        month=2,
        index="105",
    )

    assert calculate_period_inflation(current, previous) == Decimal("5.0000")


def test_missing_previous_period() -> None:
    assert (
        calculate_period_inflation(
            create_observation(),
            None,
        )
        is None
    )


def test_missing_current_index() -> None:
    previous = create_observation(month=1)

    current = create_observation(
        month=2,
        index=None,
    )

    assert calculate_period_inflation(current, previous) is None


def test_missing_previous_index() -> None:
    previous = create_observation(
        month=1,
        index=None,
    )

    current = create_observation(month=2)

    assert calculate_period_inflation(current, previous) is None


def test_both_indices_missing() -> None:
    previous = create_observation(
        month=1,
        index=None,
    )

    current = create_observation(
        month=2,
        index=None,
    )

    assert calculate_period_inflation(current, previous) is None


# Complete inflation engine


def test_calculate_complete_series(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert len(results) == 13

    assert sum(record.has_mom_inflation for record in results) == 12

    assert sum(record.has_yoy_inflation for record in results) == 1


def test_first_month_has_no_inflation(
    observations: list[CpiObservation],
) -> None:
    first = calculate_inflation(observations)[0]

    assert first.mom_inflation_pct is None
    assert first.yoy_inflation_pct is None


def test_first_twelve_months_have_no_yoy(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert all(record.yoy_inflation_pct is None for record in results[:12])


def test_correct_monthly_comparison(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert results[1].mom_inflation_pct == Decimal("1.0000")


def test_correct_annual_comparison(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert results[-1].observation_date == date(2025, 1, 1)

    assert results[-1].yoy_inflation_pct == Decimal("12.0000")


def test_monthly_comparison_across_year_boundary(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert results[-1].mom_inflation_pct == Decimal("0.9009")


def test_calendar_gap_not_treated_as_previous_month() -> None:
    records = [
        create_observation(month=1, index="100"),
        create_observation(month=3, index="110"),
    ]

    results = calculate_inflation(records)

    assert results[1].mom_inflation_pct is None


def test_annual_comparison_with_intermediate_gaps() -> None:
    records = [
        create_observation(
            year=2024,
            month=1,
            index="100",
        ),
        create_observation(
            year=2025,
            month=1,
            index="110",
        ),
    ]

    results = calculate_inflation(records)

    assert results[1].mom_inflation_pct is None

    assert results[1].yoy_inflation_pct == Decimal("10.0000")


def test_missing_index_interrupts_monthly_calculation() -> None:
    records = [
        create_observation(month=1, index="100"),
        create_observation(month=2, index=None),
        create_observation(month=3, index="105"),
        create_observation(month=4, index="110"),
    ]

    results = calculate_inflation(records)

    assert results[1].mom_inflation_pct is None
    assert results[2].mom_inflation_pct is None

    assert results[3].mom_inflation_pct == Decimal("4.7619")


def test_missing_annual_reference() -> None:
    records = [
        create_observation(
            year=2024,
            month=1,
            index=None,
        ),
        create_observation(
            year=2025,
            month=1,
            index="110",
        ),
    ]

    results = calculate_inflation(records)

    assert results[1].yoy_inflation_pct is None


def test_independent_series_calculations() -> None:
    records = [
        create_observation(month=1, index="100"),
        create_observation(month=2, index="105"),
        create_observation(
            month=1,
            index="200",
            series_id="fuel",
        ),
        create_observation(
            month=2,
            index="180",
            series_id="fuel",
        ),
    ]

    results = calculate_inflation(records)

    lookup = {record.primary_key: record for record in results}

    headline = lookup[(date(2024, 2, 1), "headline_cpi")]

    fuel = lookup[(date(2024, 2, 1), "fuel")]

    assert headline.mom_inflation_pct == Decimal("5.0000")

    assert fuel.mom_inflation_pct == Decimal("-10.0000")


def test_inflation_output_is_sorted(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(list(reversed(observations)))

    assert results == sorted(
        results,
        key=lambda record: record.primary_key,
    )


def test_input_order_does_not_affect_results(
    observations: list[CpiObservation],
) -> None:
    assert calculate_inflation(observations) == calculate_inflation(
        list(reversed(observations))
    )


def test_calculation_is_deterministic(
    observations: list[CpiObservation],
) -> None:
    assert calculate_inflation(observations) == calculate_inflation(observations)


def test_calculation_is_idempotent(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert calculate_inflation(results) == results


def test_original_observations_unchanged(
    observations: list[CpiObservation],
) -> None:
    original = observations.copy()

    calculate_inflation(observations)

    assert observations == original

    assert all(
        record.mom_inflation_pct is None and record.yoy_inflation_pct is None
        for record in observations
    )


def test_calculation_preserves_all_other_fields(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    for original, updated in zip(
        observations,
        results,
        strict=True,
    ):
        restored = replace(
            updated,
            mom_inflation_pct=None,
            yoy_inflation_pct=None,
        )

        assert restored == original


def test_calculation_creates_new_records(
    observations: list[CpiObservation],
) -> None:
    results = calculate_inflation(observations)

    assert all(
        original is not updated
        for original, updated in zip(
            observations,
            results,
            strict=True,
        )
    )


def test_calculation_rejects_duplicate_keys() -> None:
    record = create_observation()

    with pytest.raises(
        ValueError,
        match="Duplicate CPI observation primary key",
    ):
        calculate_inflation([record, record])


def test_calculation_rejects_incompatible_base_periods() -> None:
    previous = create_observation(month=1)

    current = replace(
        create_observation(month=2),
        index_base_period="Dec 2025 = 100",
    )

    with pytest.raises(
        ValueError,
        match="Incompatible CPI comparison.*index_base_period",
    ):
        calculate_inflation([previous, current])


def test_calculation_rejects_invalid_index() -> None:
    with pytest.raises(
        ValueError,
        match="finite and positive",
    ):
        calculate_inflation([create_observation(index="0")])


def test_calculation_custom_precision() -> None:
    records = [
        create_observation(month=1, index="100"),
        create_observation(month=2, index="103.456"),
    ]

    results = calculate_inflation(
        records,
        decimal_places=2,
    )

    assert results[1].mom_inflation_pct == Decimal("3.46")


def test_empty_dataset() -> None:
    assert calculate_inflation([]) == []


def test_single_observation() -> None:
    results = calculate_inflation([create_observation()])

    assert len(results) == 1
    assert results[0].mom_inflation_pct is None
    assert results[0].yoy_inflation_pct is None


def test_invalid_engine_precision() -> None:
    with pytest.raises(
        ValueError,
        match="Decimal places must be an integer",
    ):
        calculate_inflation(
            [],
            decimal_places=-1,
        )
