from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

import pytest

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.quality import run_quality_checks


def test_valid_dataset(
    valid_records: list[FuelPriceRecord],
) -> None:
    report = run_quality_checks(valid_records)

    assert report.passed
    assert report.total_records == 14
    assert report.error_count == 0
    assert report.warning_count == 0
    assert report.completeness == 100.0


def test_empty_dataset() -> None:
    report = run_quality_checks([])

    assert not report.passed
    assert report.error_count == 1
    assert report.issues[0].rule == "empty_dataset"


def test_structural_failure_skips_anomalies(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records.append(valid_records[0])

    with patch("za_fuel_pipeline.validation.quality.detect_anomalies") as mock_detect:
        report = run_quality_checks(valid_records)

    assert not report.passed
    mock_detect.assert_not_called()


def test_combined_warnings(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    valid_records[8] = replace(
        valid_records[8],
        raw_price="2000",
        price_cents_per_litre=Decimal("2000"),
        price_zar_per_litre=Decimal("20"),
    )

    report = run_quality_checks(valid_records)

    assert report.passed
    assert report.error_count == 0
    assert report.warning_count == 3
    assert report.missing_records == 1
    assert report.available_records == 13

    assert {issue.rule for issue in report.issues} == {
        "missing_price",
        "unusual_monthly_change",
        "regional_price_inversion",
    }


def test_custom_threshold(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[7] = replace(
        valid_records[7],
        raw_price="1650",
        price_cents_per_litre=Decimal("1650"),
        price_zar_per_litre=Decimal("16.50"),
    )

    default_report = run_quality_checks(valid_records)

    custom_report = run_quality_checks(
        valid_records,
        threshold=Decimal("10"),
    )

    assert default_report.warning_count == 0
    assert custom_report.warning_count == 1


def test_invalid_threshold(
    valid_records: list[FuelPriceRecord],
) -> None:
    with pytest.raises(ValueError):
        run_quality_checks(
            valid_records,
            threshold=Decimal("0"),
        )


def test_records_remain_unchanged(
    valid_records: list[FuelPriceRecord],
) -> None:
    original = valid_records.copy()

    run_quality_checks(valid_records)

    assert valid_records == original
