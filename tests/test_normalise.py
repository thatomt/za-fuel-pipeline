"""Unit tests for fuel-price value normalisation."""

from datetime import date
from decimal import Decimal

import pytest

from za_fuel_pipeline.transform.normalise import (
    cents_to_zar,
    create_price_date,
    normalise_month,
    normalise_price,
    normalise_region,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Jan", 1),
        ("February", 2),
        ("Mar", 3),
        ("Apr", 4),
        ("May", 5),
        ("Jun", 6),
        ("Jul", 7),
        ("July", 7),
        ("Aug", 8),
        ("Sep", 9),
        ("Sept", 9),
        ("September", 9),
        ("Oct", 10),
        ("Nov", 11),
        ("DEC", 12),
        (" Jan ", 1),
        ("Feb.", 2),
    ],
)
def test_normalise_month(
    value: str,
    expected: int,
) -> None:
    """Convert valid month labels into month numbers."""

    assert normalise_month(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        " ",
        "Ytd",
        "Avg",
        "Ytd Avg",
        "2022",
        "Unknown",
    ],
)
def test_unrecognised_month(
    value: str | None,
) -> None:
    """Ignore labels that do not represent months."""

    assert normalise_month(value) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1936.00", Decimal("1936.00")),
        ("2295,00", Decimal("2295.00")),
        ("1 699.288", Decimal("1699.288")),
        ("1014.788", Decimal("1014.788")),
        ("1482", Decimal("1482")),
        ("2122,87", Decimal("2122.87")),
        (" 1936.00 ", Decimal("1936.00")),
        ("1\u00a0699.288", Decimal("1699.288")),
        ("1\u202f699.288", Decimal("1699.288")),
        ("2 112.00", Decimal("2112.00")),
        ("1 298.618", Decimal("1298.618")),
        ("0", Decimal("0")),
    ],
)
def test_normalise_price(
    value: str,
    expected: Decimal,
) -> None:
    """Parse valid prices without losing decimal precision."""

    result = normalise_price(value)

    assert isinstance(result, Decimal)
    assert result == expected


@pytest.mark.parametrize("value", [None, "", " ", "\n"])
def test_missing_price(value: str | None) -> None:
    """Preserve missing prices as None."""

    assert normalise_price(value) is None


@pytest.mark.parametrize(
    "value",
    [
        "invalid",
        "N/A",
        "R19.36",
        "-1936.00",
        "1,234.56",
        "12 34.56",
        "NaN",
        "Infinity",
        "12..34",
        "1e3",
    ],
)
def test_invalid_price(value: str) -> None:
    """Reject unsupported or malformed price formats."""

    with pytest.raises(ValueError, match="Invalid fuel price"):
        normalise_price(value)


@pytest.mark.parametrize(
    ("cents", "expected"),
    [
        ("1936.00", "19.36"),
        ("2295.00", "22.95"),
        ("1014.788", "10.14788"),
        ("1699.288", "16.99288"),
        ("0", "0"),
    ],
)
def test_cents_to_zar(
    cents: str,
    expected: str,
) -> None:
    """Convert cents into rand using Decimal arithmetic."""

    assert cents_to_zar(Decimal(cents)) == Decimal(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Reef", "inland"),
        ("Inland", "inland"),
        ("Coast", "coastal"),
        ("Coastal", "coastal"),
        (" INLAND ", "inland"),
        ("COAST", "coastal"),
    ],
)
def test_normalise_region(
    value: str,
    expected: str,
) -> None:
    """Standardise published region labels."""

    assert normalise_region(value) == expected


@pytest.mark.parametrize("value", ["Unknown", "", "Gauteng"])
def test_invalid_region(value: str) -> None:
    """Reject unrecognised reference regions."""

    with pytest.raises(
        ValueError,
        match="Unknown fuel-price region",
    ):
        normalise_region(value)


@pytest.mark.parametrize(
    ("year", "month", "expected"),
    [
        (2022, 9, date(2022, 9, 1)),
        (2024, 12, date(2024, 12, 1)),
        (2014, 1, date(2014, 1, 1)),
        (2024, 2, date(2024, 2, 1)),
    ],
)
def test_create_price_date(
    year: int,
    month: int,
    expected: date,
) -> None:
    """Generate the first day of a reporting month."""

    assert create_price_date(year, month) == expected


@pytest.mark.parametrize("month", [0, 13, -1])
def test_invalid_price_date(month: int) -> None:
    """Reject invalid reporting months."""

    with pytest.raises(ValueError):
        create_price_date(2024, month)
