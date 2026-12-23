import json
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.quality import run_quality_checks
from za_fuel_pipeline.validation.reporting import (
    build_quality_report,
    save_quality_report,
)


def test_report_structure(
    valid_records: list[FuelPriceRecord],
) -> None:
    report = run_quality_checks(valid_records)
    document = build_quality_report(report)

    assert document["schema_version"] == "1.0"
    assert document["dataset"] == "fuel_prices"
    assert document["validation_passed"] is True

    assert document["summary"] == {
        "total_records": 14,
        "available_records": 14,
        "missing_records": 0,
        "completeness_percentage": 100.0,
        "error_count": 0,
        "warning_count": 0,
    }

    assert document["findings_by_rule"] == {}
    assert document["issues"] == []


def test_valid_run_identifier(
    valid_records: list[FuelPriceRecord],
) -> None:
    report = run_quality_checks(valid_records)
    document = build_quality_report(report)

    identifier = UUID(document["run_id"])

    assert identifier.version == 4


def test_utc_timestamp(
    valid_records: list[FuelPriceRecord],
) -> None:
    report = run_quality_checks(valid_records)
    document = build_quality_report(report)

    timestamp = datetime.fromisoformat(document["generated_at"])

    assert timestamp.utcoffset() == timedelta(0)


def test_custom_threshold(
    valid_records: list[FuelPriceRecord],
) -> None:
    threshold = Decimal("15")
    report = run_quality_checks(
        valid_records,
        threshold=threshold,
    )

    document = build_quality_report(
        report,
        threshold=threshold,
    )

    assert document["configuration"] == {
        "monthly_change_threshold_percentage": "15",
    }


def test_warning_serialisation(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    report = run_quality_checks(valid_records)
    document = build_quality_report(report)

    assert document["validation_passed"] is True
    assert document["summary"]["warning_count"] == 1
    assert document["summary"]["missing_records"] == 1

    assert document["findings_by_rule"] == {
        "missing_price": 1,
    }

    issue = document["issues"][0]

    assert issue["rule"] == "missing_price"
    assert issue["severity"] == "warning"
    assert issue["price_date"] == "2022-01-01"
    assert issue["series_id"] == "petrol_93_inland"
    assert issue["message"]


def test_failed_report() -> None:
    report = run_quality_checks([])
    document = build_quality_report(report)

    assert document["validation_passed"] is False
    assert document["summary"]["error_count"] == 1
    assert document["summary"]["total_records"] == 0

    assert document["findings_by_rule"] == {
        "empty_dataset": 1,
    }

    issue = document["issues"][0]

    assert issue["severity"] == "error"
    assert issue["price_date"] is None
    assert issue["series_id"] is None


def test_save_quality_report(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    report = run_quality_checks(valid_records)

    output_path = save_quality_report(
        report,
        tmp_path / "reports",
    )

    assert output_path.is_file()
    assert output_path.suffix == ".json"
    assert output_path.name.startswith("fuel_quality_")

    document = json.loads(output_path.read_text(encoding="utf-8"))

    assert document["validation_passed"] is True
    assert document["summary"]["total_records"] == 14
    assert document["run_id"] in output_path.name


def test_reports_are_not_overwritten(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    report = run_quality_checks(valid_records)

    first = save_quality_report(report, tmp_path)
    second = save_quality_report(report, tmp_path)

    assert first != second
    assert first.is_file()
    assert second.is_file()

    assert len(list(tmp_path.glob("*.json"))) == 2


def test_save_failed_report(
    tmp_path: Path,
) -> None:
    report = run_quality_checks([])

    output_path = save_quality_report(
        report,
        tmp_path,
    )

    document = json.loads(output_path.read_text(encoding="utf-8"))

    assert document["validation_passed"] is False
    assert document["summary"]["error_count"] == 1


def test_temporary_file_removed(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    report = run_quality_checks(valid_records)

    save_quality_report(report, tmp_path)

    assert list(tmp_path.glob("*.part")) == []


def test_failed_write_cleans_temporary_file(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    report = run_quality_checks(valid_records)

    with (
        patch(
            "za_fuel_pipeline.validation.reporting.json.dump",
            side_effect=OSError("Write failed"),
        ),
        pytest.raises(OSError, match="Write failed"),
    ):
        save_quality_report(report, tmp_path)

    assert list(tmp_path.iterdir()) == []
