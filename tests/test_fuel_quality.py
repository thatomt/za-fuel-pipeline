from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.fuel_quality import (
    validate_fuel_prices,
)


def test_valid_dataset(
    valid_records: list[FuelPriceRecord],
) -> None:
    report = validate_fuel_prices(valid_records)

    assert report.passed
    assert report.total_records == 14
    assert report.available_records == 14
    assert report.missing_records == 0
    assert report.error_count == 0
    assert report.warning_count == 0
    assert report.completeness == 100.0


def test_empty_dataset() -> None:
    report = validate_fuel_prices([])

    assert not report.passed
    assert report.total_records == 0
    assert report.completeness == 0.0
    assert report.error_count == 1
    assert report.issues[0].rule == "empty_dataset"


def test_duplicate_record(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records.append(valid_records[0])

    report = validate_fuel_prices(valid_records)

    assert not report.passed
    assert any(issue.rule == "duplicate_record" for issue in report.issues)


def test_missing_price_warning(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    report = validate_fuel_prices(valid_records)

    assert report.passed
    assert report.error_count == 0
    assert report.warning_count == 1
    assert report.missing_records == 1
    assert report.available_records == 13
    assert report.completeness == pytest.approx(13 / 14 * 100)
    assert report.issues[0].rule == "missing_price"


@pytest.mark.parametrize(
    ("changes", "expected_rule"),
    [
        (
            {"series_id": "unknown"},
            "unknown_series",
        ),
        (
            {"fuel_type": "unknown"},
            "series_mismatch",
        ),
        (
            {"fuel_grade": "unknown"},
            "series_mismatch",
        ),
        (
            {"region": "coastal"},
            "series_mismatch",
        ),
        (
            {"source_column": 8},
            "series_mismatch",
        ),
        (
            {"price_basis": "unknown"},
            "series_mismatch",
        ),
        (
            {"year": 2023},
            "invalid_date",
        ),
        (
            {"month": 3},
            "invalid_date",
        ),
        (
            {"price_date": date(2022, 1, 15)},
            "invalid_date",
        ),
        (
            {"source_region": "Coast"},
            "region_mismatch",
        ),
        (
            {"source_region": "Unknown"},
            "invalid_source_region",
        ),
        (
            {"source_dataset_id": ""},
            "invalid_lineage",
        ),
        (
            {"source_file": ""},
            "invalid_lineage",
        ),
        (
            {"source_url": "http://example.com"},
            "invalid_lineage",
        ),
        (
            {"source_sha256": "invalid"},
            "invalid_lineage",
        ),
        (
            {"source_sha256": "z" * 64},
            "invalid_lineage",
        ),
        (
            {"source_page": 0},
            "invalid_lineage",
        ),
        (
            {"source_table": 0},
            "invalid_lineage",
        ),
        (
            {"source_rows": ()},
            "invalid_lineage",
        ),
        (
            {"source_rows": (-1,)},
            "invalid_lineage",
        ),
        (
            {"is_missing": True},
            "inconsistent_missing_price",
        ),
        (
            {"price_cents_per_litre": None},
            "inconsistent_available_price",
        ),
        (
            {"price_zar_per_litre": None},
            "inconsistent_available_price",
        ),
        (
            {"price_cents_per_litre": Decimal("NaN")},
            "non_finite_price",
        ),
        (
            {"price_zar_per_litre": Decimal("Infinity")},
            "non_finite_price",
        ),
        (
            {"price_cents_per_litre": Decimal("0")},
            "non_positive_price",
        ),
        (
            {"price_zar_per_litre": Decimal("-1")},
            "non_positive_price",
        ),
        (
            {"price_zar_per_litre": Decimal("99")},
            "currency_conversion_mismatch",
        ),
        (
            {"raw_price": "999"},
            "raw_price_mismatch",
        ),
        (
            {"raw_price": None},
            "raw_price_mismatch",
        ),
        (
            {"raw_price": "invalid"},
            "invalid_raw_price",
        ),
    ],
)
def test_invalid_record(
    valid_records: list[FuelPriceRecord],
    changes: dict[str, Any],
    expected_rule: str,
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        **changes,
    )

    report = validate_fuel_prices(valid_records)

    assert not report.passed

    assert any(
        issue.rule == expected_rule and issue.severity == "error"
        for issue in report.issues
    )


def test_missing_series_record(
    valid_records: list[FuelPriceRecord],
) -> None:
    removed = valid_records.pop(0)

    report = validate_fuel_prices(valid_records)

    assert not report.passed

    assert any(
        issue.rule == "missing_series_record"
        and issue.series_id == removed.series_id
        and issue.price_date == removed.price_date
        for issue in report.issues
    )


def test_missing_month(
    valid_records: list[FuelPriceRecord],
) -> None:
    records = [
        replace(
            record,
            price_date=date(2022, 3, 1),
            month=3,
        )
        if record.month == 2
        else record
        for record in valid_records
    ]

    report = validate_fuel_prices(records)

    assert not report.passed

    assert any(
        issue.rule == "missing_month" and issue.price_date == date(2022, 2, 1)
        for issue in report.issues
    )


def test_year_boundary(
    valid_records: list[FuelPriceRecord],
) -> None:
    records = [
        replace(
            record,
            price_date=date(2021, 12, 1),
            year=2021,
            month=12,
        )
        if record.month == 1
        else replace(
            record,
            price_date=date(2022, 1, 1),
            month=1,
        )
        for record in valid_records
    ]

    report = validate_fuel_prices(records)

    assert report.passed
    assert report.error_count == 0
