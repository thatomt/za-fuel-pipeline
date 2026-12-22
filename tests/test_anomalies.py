from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.anomalies import (
    calculate_percentage_change,
    detect_anomalies,
    detect_monthly_anomalies,
    detect_regional_anomalies,
    is_consecutive_month,
)


def update_price(
    record: FuelPriceRecord,
    price: Decimal,
) -> FuelPriceRecord:
    """Replace a price while preserving monetary consistency."""

    cents = price * Decimal("100")

    return replace(
        record,
        raw_price=str(cents),
        price_cents_per_litre=cents,
        price_zar_per_litre=price,
    )


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (date(2022, 1, 1), date(2022, 2, 1), True),
        (date(2021, 12, 1), date(2022, 1, 1), True),
        (date(2022, 1, 1), date(2022, 3, 1), False),
        (date(2022, 1, 1), date(2022, 1, 1), False),
        (date(2022, 2, 1), date(2022, 1, 1), False),
    ],
)
def test_consecutive_months(
    previous: date,
    current: date,
    expected: bool,
) -> None:
    assert is_consecutive_month(previous, current) is expected


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        ("10", "12", "20"),
        ("10", "8", "-20"),
        ("10", "10", "0"),
        ("20", "30", "50"),
        ("20", "10", "-50"),
    ],
)
def test_percentage_change(
    previous: str,
    current: str,
    expected: str,
) -> None:
    assert calculate_percentage_change(
        Decimal(previous),
        Decimal(current),
    ) == Decimal(expected)


@pytest.mark.parametrize(
    ("previous", "current"),
    [
        ("0", "10"),
        ("-1", "10"),
        ("10", "0"),
        ("10", "-1"),
        ("NaN", "10"),
        ("10", "Infinity"),
    ],
)
def test_invalid_percentage_prices(
    previous: str,
    current: str,
) -> None:
    with pytest.raises(ValueError):
        calculate_percentage_change(
            Decimal(previous),
            Decimal(current),
        )


@pytest.mark.parametrize(
    "threshold",
    ["0", "-1", "NaN", "Infinity"],
)
def test_invalid_threshold(
    valid_records: list[FuelPriceRecord],
    threshold: str,
) -> None:
    with pytest.raises(ValueError):
        detect_monthly_anomalies(
            valid_records,
            Decimal(threshold),
        )


def test_no_anomalies(
    valid_records: list[FuelPriceRecord],
) -> None:
    assert detect_anomalies(valid_records) == []


def test_empty_records() -> None:
    assert detect_anomalies([]) == []


@pytest.mark.parametrize(
    ("price", "expected_count"),
    [
        ("18.00", 1),
        ("12.00", 1),
        ("19.00", 1),
        ("11.00", 1),
        ("17.99", 0),
        ("12.01", 0),
    ],
)
def test_monthly_threshold(
    valid_records: list[FuelPriceRecord],
    price: str,
    expected_count: int,
) -> None:
    valid_records[7] = update_price(
        valid_records[7],
        Decimal(price),
    )

    issues = detect_monthly_anomalies(valid_records)

    assert len(issues) == expected_count

    if issues:
        assert issues[0].rule == "unusual_monthly_change"
        assert issues[0].severity == "warning"
        assert issues[0].price_date == date(2022, 2, 1)
        assert issues[0].series_id == "petrol_93_inland"


def test_custom_threshold(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[7] = update_price(
        valid_records[7],
        Decimal("16.50"),
    )

    assert (
        len(
            detect_monthly_anomalies(
                valid_records,
                Decimal("10"),
            )
        )
        == 1
    )

    assert detect_monthly_anomalies(valid_records) == []


def test_monthly_gap(
    valid_records: list[FuelPriceRecord],
) -> None:
    previous = valid_records[0]

    current = replace(
        update_price(
            valid_records[7],
            Decimal("30"),
        ),
        price_date=date(2022, 3, 1),
        month=3,
    )

    assert detect_monthly_anomalies([previous, current]) == []


def test_missing_monthly_price(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[7] = replace(
        valid_records[7],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    assert detect_monthly_anomalies(valid_records) == []


def test_null_monthly_price(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[7] = replace(
        valid_records[7],
        price_zar_per_litre=None,
    )

    assert detect_monthly_anomalies(valid_records) == []


@pytest.mark.parametrize("index", [1, 4, 5])
def test_regional_inversion(
    valid_records: list[FuelPriceRecord],
    index: int,
) -> None:
    valid_records[index] = update_price(
        valid_records[index],
        Decimal("16"),
    )

    issues = detect_regional_anomalies(valid_records)

    assert len(issues) == 1
    assert issues[0].rule == "regional_price_inversion"
    assert issues[0].severity == "warning"
    assert issues[0].series_id == (valid_records[index].series_id)


def test_equal_regional_prices(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[1] = update_price(
        valid_records[1],
        Decimal("15"),
    )

    assert detect_regional_anomalies(valid_records) == []


def test_missing_regional_record(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records.pop(1)

    assert detect_regional_anomalies(valid_records) == []


def test_missing_regional_price(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[1] = replace(
        valid_records[1],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    assert detect_regional_anomalies(valid_records) == []


def test_null_regional_price(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[1] = replace(
        valid_records[1],
        price_zar_per_litre=None,
    )

    assert detect_regional_anomalies(valid_records) == []


def test_combined_anomalies(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[8] = update_price(
        valid_records[8],
        Decimal("20"),
    )

    issues = detect_anomalies(valid_records)

    assert len(issues) == 2

    assert {issue.rule for issue in issues} == {
        "unusual_monthly_change",
        "regional_price_inversion",
    }


def test_original_records_preserved(
    valid_records: list[FuelPriceRecord],
) -> None:
    original = valid_records.copy()

    detect_anomalies(valid_records)

    assert valid_records == original


def test_unsorted_records(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[7] = update_price(
        valid_records[7],
        Decimal("20"),
    )

    expected = detect_anomalies(valid_records)

    valid_records.reverse()

    assert detect_anomalies(valid_records) == expected
