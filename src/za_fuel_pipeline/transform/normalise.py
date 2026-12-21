"""Normalise raw values extracted from fuel-price documents."""

import re
from datetime import date
from decimal import Decimal

MONTHS: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def normalise_month(value: str | None) -> int | None:
    """Convert a recognised month label to its month number."""

    if value is None:
        return None

    label = value.strip().casefold().rstrip(".")

    return MONTHS.get(label)


def normalise_price(value: str | None) -> Decimal | None:
    """Convert a raw price in cents per litre to a Decimal."""

    if value is None or not value.strip():
        return None

    cleaned = value.strip()

    pattern = r"(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)(?:[.,][0-9]+)?"

    if re.fullmatch(pattern, cleaned) is None:
        raise ValueError(f"Invalid fuel price: {value!r}")

    cleaned = re.sub(r"\s+", "", cleaned)
    cleaned = cleaned.replace(",", ".")

    return Decimal(cleaned)


def cents_to_zar(value: Decimal) -> Decimal:
    """Convert cents per litre to rand per litre."""

    return value / Decimal("100")


def normalise_region(value: str) -> str:
    """Map published region labels to reference categories."""

    region = value.strip().casefold()

    mapping = {
        "inland": "inland",
        "reef": "inland",
        "coast": "coastal",
        "coastal": "coastal",
    }

    if region not in mapping:
        raise ValueError(f"Unknown fuel-price region: {value!r}")

    return mapping[region]


def create_price_date(year: int, month: int) -> date:
    """Represent a monthly observation using the month's first day."""

    return date(year, month, 1)
