import json
from collections import Counter
from datetime import date
from pathlib import Path

from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    FuelPriceRecord,
)


def load_allowed_missing_months(
    config_path: Path,
) -> set[date]:
    """Load explicitly permitted missing price months."""

    data = json.loads(config_path.read_text(encoding="utf-8"))

    if not isinstance(data, dict):
        raise ValueError("Expected a coverage configuration object.")

    if data.get("dataset") != "fuel_prices":
        raise ValueError("Invalid coverage configuration dataset.")

    if data.get("schema_version") != "1.0":
        raise ValueError("Unsupported coverage configuration version.")

    entries = data.get("allowed_missing_months")

    if not isinstance(entries, list):
        raise ValueError("allowed_missing_months must be a list.")

    allowed: set[date] = set()

    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid missing month entry.")

        year = entry.get("year")
        month = entry.get("month")
        reason = entry.get("reason")

        if type(year) is not int or type(month) is not int:
            raise ValueError("Missing month year and month must be integers.")

        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Missing month must have a documented reason.")

        missing_date = date(year, month, 1)

        if missing_date in allowed:
            raise ValueError(f"Duplicate allowed missing month: {missing_date}")

        allowed.add(missing_date)

    return allowed


def get_expected_record_keys(
    sources: list[DatasetSource],
) -> set[tuple[date, str]]:
    """Generate expected monthly keys for all registered years."""

    years = [source.year for source in sources]

    if not years:
        raise ValueError("No registered source years.")

    if len(years) != len(set(years)):
        raise ValueError("Duplicate registered source years.")

    return {
        (date(year, month, 1), series.series_id)
        for year in years
        for month in range(1, 13)
        for series in FUEL_SERIES
    }


def validate_monthly_coverage(
    records: list[FuelPriceRecord],
    sources: list[DatasetSource],
    allowed_missing_months: set[date],
) -> None:
    """Require complete monthly keys and permitted missing prices."""

    expected_keys = get_expected_record_keys(sources)

    key_counts = Counter((record.price_date, record.series_id) for record in records)

    actual_keys = set(key_counts)

    expected_dates = {price_date for price_date, _ in expected_keys}

    invalid_exceptions = allowed_missing_months - expected_dates

    if invalid_exceptions:
        raise ValueError(
            "Allowed missing months outside registered coverage: "
            f"{sorted(invalid_exceptions)}"
        )

    duplicate_keys = {key for key, count in key_counts.items() if count > 1}

    missing_keys = expected_keys - actual_keys
    unexpected_keys = actual_keys - expected_keys

    problems: list[str] = []

    if duplicate_keys:
        problems.append(f"Duplicate record keys: {sorted(duplicate_keys)}")

    if missing_keys:
        problems.append(f"Missing expected record keys: {sorted(missing_keys)}")

    if unexpected_keys:
        problems.append(f"Unexpected record keys: {sorted(unexpected_keys)}")

    unexpected_missing = [
        (record.price_date, record.series_id)
        for record in records
        if (
            record.is_missing
            or record.price_zar_per_litre is None
            or record.price_cents_per_litre is None
        )
        and record.price_date not in allowed_missing_months
    ]

    if unexpected_missing:
        problems.append(f"Unexpected missing prices: {sorted(unexpected_missing)}")

    if problems:
        raise ValueError("Monthly coverage validation failed: " + "; ".join(problems))
