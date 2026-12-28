import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest

from za_fuel_pipeline.validation.cpi_coverage import (
    CpiCoverageReport,
)
from za_fuel_pipeline.validation.cpi_lineage import (
    CpiLineageIssue,
    CpiLineageReport,
)
from za_fuel_pipeline.validation.cpi_quality import (
    CpiQualityIssue,
    CpiQualityReport,
)
from za_fuel_pipeline.validation.cpi_reporting import (
    REPORT_SCHEMA_VERSION,
    build_coverage_section,
    build_cpi_validation_report,
    build_data_quality_section,
    build_lineage_section,
    save_cpi_validation_report,
    serialise_keys,
    validate_report_consistency,
)


@pytest.fixture
def quality() -> CpiQualityReport:
    """Create a successful data quality report."""

    return CpiQualityReport(
        total_records=13,
        available_indices=13,
        missing_indices=0,
        available_mom_rates=12,
        available_yoy_rates=1,
        issues=(),
    )


@pytest.fixture
def coverage() -> CpiCoverageReport:
    """Create a complete historical coverage report."""

    return CpiCoverageReport(
        expected_series=1,
        expected_periods=13,
        expected_records=13,
        actual_records=13,
        unique_records=13,
        missing_keys=(),
        unexpected_keys=(),
        duplicate_keys=(),
        missing_index_keys=(),
        allow_missing_indices=False,
    )


@pytest.fixture
def lineage() -> CpiLineageReport:
    """Create a successful source lineage report."""

    return CpiLineageReport(
        dataset_id="cpi_history_test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=13,
        reconciled_records=13,
        issues=(),
    )


# Observation key serialisation


def test_serialise_empty_keys() -> None:
    assert serialise_keys(()) == []


def test_serialise_single_key() -> None:
    keys = ((date(2024, 1, 1), "headline_cpi"),)

    assert serialise_keys(keys) == [
        {
            "observation_date": "2024-01-01",
            "series_id": "headline_cpi",
        }
    ]


def test_serialise_multiple_keys() -> None:
    keys = (
        (date(2024, 1, 1), "headline_cpi"),
        (date(2024, 2, 1), "fuel"),
    )

    assert serialise_keys(keys) == [
        {
            "observation_date": "2024-01-01",
            "series_id": "headline_cpi",
        },
        {
            "observation_date": "2024-02-01",
            "series_id": "fuel",
        },
    ]


# Data quality report section


def test_successful_quality_section(
    quality: CpiQualityReport,
) -> None:
    section = build_data_quality_section(quality)

    assert section["passed"] is True
    assert section["total_records"] == 13
    assert section["available_indices"] == 13
    assert section["missing_indices"] == 0
    assert section["available_mom_rates"] == 12
    assert section["available_yoy_rates"] == 1
    assert section["index_completeness_percentage"] == 100.0
    assert section["mom_completeness_percentage"] == 92.31
    assert section["yoy_completeness_percentage"] == 7.69
    assert section["error_count"] == 0
    assert section["warning_count"] == 0
    assert section["findings_by_rule"] == {}
    assert section["issues"] == []


def test_quality_issue_serialisation(
    quality: CpiQualityReport,
) -> None:
    issue = CpiQualityIssue(
        rule="invalid_index",
        severity="error",
        message="Invalid CPI index.",
        observation_date=date(2024, 1, 1),
        series_id="headline_cpi",
    )

    report = replace(
        quality,
        issues=(issue,),
    )

    section = build_data_quality_section(report)

    assert section["passed"] is False
    assert section["error_count"] == 1

    assert section["issues"] == [
        {
            "rule": "invalid_index",
            "severity": "error",
            "message": "Invalid CPI index.",
            "observation_date": "2024-01-01",
            "series_id": "headline_cpi",
        }
    ]


def test_quality_issue_without_observation(
    quality: CpiQualityReport,
) -> None:
    report = replace(
        quality,
        issues=(
            CpiQualityIssue(
                rule="empty_dataset",
                severity="error",
                message="No observations.",
            ),
        ),
    )

    section = build_data_quality_section(report)

    assert section["issues"][0]["observation_date"] is None
    assert section["issues"][0]["series_id"] is None


def test_quality_findings_grouped_by_rule(
    quality: CpiQualityReport,
) -> None:
    report = replace(
        quality,
        issues=(
            CpiQualityIssue(
                rule="invalid_index",
                severity="error",
                message="First error.",
            ),
            CpiQualityIssue(
                rule="invalid_index",
                severity="error",
                message="Second error.",
            ),
            CpiQualityIssue(
                rule="missing_index",
                severity="warning",
                message="Missing index.",
            ),
        ),
    )

    section = build_data_quality_section(report)

    assert section["error_count"] == 2
    assert section["warning_count"] == 1

    assert section["findings_by_rule"] == {
        "invalid_index": 2,
        "missing_index": 1,
    }


def test_quality_warning_does_not_fail_report(
    quality: CpiQualityReport,
) -> None:
    report = replace(
        quality,
        issues=(
            CpiQualityIssue(
                rule="missing_index",
                severity="warning",
                message="Missing index.",
            ),
        ),
    )

    section = build_data_quality_section(report)

    assert section["passed"] is True
    assert section["error_count"] == 0
    assert section["warning_count"] == 1


# Historical coverage section


def test_successful_coverage_section(
    coverage: CpiCoverageReport,
) -> None:
    section = build_coverage_section(coverage)

    assert section["passed"] is True
    assert section["expected_series"] == 1
    assert section["expected_periods"] == 13
    assert section["expected_records"] == 13
    assert section["actual_records"] == 13
    assert section["unique_records"] == 13
    assert section["coverage_percentage"] == 100.0
    assert section["allow_missing_indices"] is False
    assert section["missing_key_count"] == 0
    assert section["unexpected_key_count"] == 0
    assert section["duplicate_key_count"] == 0
    assert section["missing_index_count"] == 0


@pytest.mark.parametrize(
    ("field", "count_field"),
    [
        ("missing_keys", "missing_key_count"),
        ("unexpected_keys", "unexpected_key_count"),
        ("duplicate_keys", "duplicate_key_count"),
        ("missing_index_keys", "missing_index_count"),
    ],
)
def test_coverage_findings_serialised(
    coverage: CpiCoverageReport,
    field: str,
    count_field: str,
) -> None:
    key = (date(2024, 1, 1), "headline_cpi")

    changes: dict[str, Any] = {
        field: (key,),
    }

    report = replace(
        coverage,
        **changes,
    )

    section = build_coverage_section(report)

    assert section["passed"] is False
    assert section[count_field] == 1

    assert section[field] == [
        {
            "observation_date": "2024-01-01",
            "series_id": "headline_cpi",
        }
    ]


def test_permissive_missing_index_policy(
    coverage: CpiCoverageReport,
) -> None:
    report = replace(
        coverage,
        allow_missing_indices=True,
        missing_index_keys=((date(2024, 1, 1), "headline_cpi"),),
    )

    section = build_coverage_section(report)

    assert section["passed"] is True
    assert section["allow_missing_indices"] is True
    assert section["missing_index_count"] == 1


# Source lineage section


def test_successful_lineage_section(
    lineage: CpiLineageReport,
) -> None:
    section = build_lineage_section(lineage)

    assert section["passed"] is True
    assert section["dataset_id"] == "cpi_history_test"
    assert section["source_sha256"] == "a" * 64
    assert section["archive_verified"] is True
    assert section["bronze_verified"] is True
    assert section["total_records"] == 13
    assert section["reconciled_records"] == 13
    assert section["reconciliation_percentage"] == 100.0
    assert section["error_count"] == 0
    assert section["findings_by_rule"] == {}
    assert section["issues"] == []


def test_lineage_issue_serialisation(
    lineage: CpiLineageReport,
) -> None:
    report = replace(
        lineage,
        reconciled_records=12,
        issues=(
            CpiLineageIssue(
                rule="incorrect_source_row",
                message="Incorrect worksheet row.",
                observation_date=date(2024, 1, 1),
                series_id="headline_cpi",
            ),
        ),
    )

    section = build_lineage_section(report)

    assert section["passed"] is False
    assert section["error_count"] == 1
    assert section["reconciliation_percentage"] == 92.31

    assert section["issues"] == [
        {
            "rule": "incorrect_source_row",
            "message": "Incorrect worksheet row.",
            "observation_date": "2024-01-01",
            "series_id": "headline_cpi",
        }
    ]


def test_lineage_issue_without_observation(
    lineage: CpiLineageReport,
) -> None:
    report = replace(
        lineage,
        reconciled_records=0,
        issues=(
            CpiLineageIssue(
                rule="empty_dataset",
                message="No observations.",
            ),
        ),
    )

    section = build_lineage_section(report)

    assert section["issues"][0]["observation_date"] is None
    assert section["issues"][0]["series_id"] is None


def test_lineage_findings_grouped_by_rule(
    lineage: CpiLineageReport,
) -> None:
    issue = CpiLineageIssue(
        rule="incorrect_source_row",
        message="Incorrect row.",
    )

    report = replace(
        lineage,
        reconciled_records=11,
        issues=(issue, issue),
    )

    section = build_lineage_section(report)

    assert section["error_count"] == 2
    assert section["findings_by_rule"] == {
        "incorrect_source_row": 2,
    }


# Report consistency


def test_consistent_record_counts(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    validate_report_consistency(
        quality,
        coverage,
        lineage,
    )


@pytest.mark.parametrize(
    "component",
    ["quality", "coverage", "lineage"],
)
def test_inconsistent_record_counts(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    component: str,
) -> None:
    if component == "quality":
        quality = replace(
            quality,
            total_records=12,
        )

    elif component == "coverage":
        coverage = replace(
            coverage,
            actual_records=12,
        )

    else:
        lineage = replace(
            lineage,
            total_records=12,
        )

    with pytest.raises(
        ValueError,
        match="record counts do not match",
    ):
        validate_report_consistency(
            quality,
            coverage,
            lineage,
        )


# Consolidated report


def test_build_successful_report(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    assert report["schema_version"] == REPORT_SCHEMA_VERSION
    assert report["dataset"] == "inflation"
    assert report["layer"] == "silver"
    assert report["provider"] == "Statistics South Africa"
    assert report["validation_passed"] is True

    summary = report["summary"]

    assert summary["total_records"] == 13
    assert summary["available_indices"] == 13
    assert summary["missing_indices"] == 0
    assert summary["available_mom_rates"] == 12
    assert summary["available_yoy_rates"] == 1
    assert summary["historical_coverage_percentage"] == 100.0
    assert summary["source_reconciliation_percentage"] == 100.0
    assert summary["data_quality_passed"] is True
    assert summary["historical_coverage_passed"] is True
    assert summary["source_lineage_passed"] is True

    assert report["data_quality"]["passed"] is True
    assert report["historical_coverage"]["passed"] is True
    assert report["source_lineage"]["passed"] is True


def test_report_has_valid_run_id(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    run_id = UUID(report["run_id"])

    assert run_id.version == 4


def test_report_timestamp_is_utc(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    timestamp = datetime.fromisoformat(report["generated_at"])

    assert timestamp.utcoffset() == timedelta(0)


def test_unique_run_identifiers(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    first = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    second = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    assert first["run_id"] != second["run_id"]


@pytest.mark.parametrize(
    "decimal_places",
    [0, 2, 4, 10],
)
def test_report_precision_configuration(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    decimal_places: int,
) -> None:
    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
        decimal_places,
    )

    configuration = report["configuration"]

    assert configuration["inflation_decimal_places"] == decimal_places

    assert configuration["inflation_rate_method"] == (
        "Calculated from published CPI indices"
    )


@pytest.mark.parametrize(
    "decimal_places",
    [-1, 11, True, 2.5, "4", None],
)
def test_invalid_report_precision(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    decimal_places: Any,
) -> None:
    with pytest.raises(ValueError):
        build_cpi_validation_report(
            quality,
            coverage,
            lineage,
            decimal_places,
        )


@pytest.mark.parametrize(
    "component",
    ["quality", "coverage", "lineage"],
)
def test_failed_component_fails_consolidated_report(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    component: str,
) -> None:
    if component == "quality":
        quality = replace(
            quality,
            issues=(
                CpiQualityIssue(
                    rule="invalid_index",
                    severity="error",
                    message="Invalid index.",
                ),
            ),
        )

    elif component == "coverage":
        coverage = replace(
            coverage,
            missing_keys=((date(2024, 1, 1), "headline_cpi"),),
        )

    else:
        lineage = replace(
            lineage,
            reconciled_records=12,
            issues=(
                CpiLineageIssue(
                    rule="incorrect_source_row",
                    message="Incorrect row.",
                ),
            ),
        )

    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    assert report["validation_passed"] is False

    expected_statuses = {
        "data_quality": component != "quality",
        "historical_coverage": component != "coverage",
        "source_lineage": component != "lineage",
    }

    for section, expected in expected_statuses.items():
        assert report[section]["passed"] is expected


def test_report_is_json_serialisable(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    report = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
    )

    encoded = json.dumps(
        report,
        allow_nan=False,
    )

    assert json.loads(encoded) == report


# Report persistence


def test_save_validation_report(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    path = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        tmp_path,
    )

    assert path.exists()
    assert path.parent == tmp_path
    assert path.suffix == ".json"
    assert path.name.startswith("cpi_validation_")

    data = json.loads(path.read_text(encoding="utf-8"))

    assert data["validation_passed"] is True
    assert data["run_id"] in path.name
    assert data["summary"]["total_records"] == 13
    assert not list(tmp_path.glob("*.part"))


def test_create_nested_report_directory(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    output_dir = tmp_path / "silver" / "inflation" / "reports"

    assert not output_dir.exists()

    path = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        output_dir,
    )

    assert output_dir.is_dir()
    assert path.is_file()


def test_multiple_reports_are_preserved(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    first = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        tmp_path,
    )

    original = first.read_bytes()

    second = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        tmp_path,
    )

    assert first != second
    assert first.read_bytes() == original
    assert second.exists()
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_failed_report_is_persisted(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    quality = replace(
        quality,
        issues=(
            CpiQualityIssue(
                rule="invalid_index",
                severity="error",
                message="Invalid CPI index.",
            ),
        ),
    )

    path = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        tmp_path,
    )

    data = json.loads(path.read_text(encoding="utf-8"))

    assert data["validation_passed"] is False
    assert data["data_quality"]["error_count"] == 1
    assert data["historical_coverage"]["passed"] is True
    assert data["source_lineage"]["passed"] is True


def test_unicode_report_content(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    message = "CPI validation — é"

    quality = replace(
        quality,
        issues=(
            CpiQualityIssue(
                rule="test_warning",
                severity="warning",
                message=message,
            ),
        ),
    )

    path = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        tmp_path,
    )

    content = path.read_text(encoding="utf-8")

    assert message in content
    assert content.endswith("\n")


def test_inconsistent_reports_are_not_saved(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    quality = replace(
        quality,
        total_records=12,
    )

    with pytest.raises(
        ValueError,
        match="record counts do not match",
    ):
        save_cpi_validation_report(
            quality,
            coverage,
            lineage,
            tmp_path,
        )

    assert not list(tmp_path.iterdir())


def test_failed_replacement_cleans_temporary_file(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    existing = tmp_path / "existing_report.json"

    existing.write_text(
        "{}",
        encoding="utf-8",
    )

    with patch.object(
        Path,
        "replace",
        side_effect=OSError("Replacement failed."),
    ):
        with pytest.raises(
            OSError,
            match="Replacement failed",
        ):
            save_cpi_validation_report(
                quality,
                coverage,
                lineage,
                tmp_path,
            )

    assert set(tmp_path.iterdir()) == {existing}
    assert existing.read_text(encoding="utf-8") == "{}"


def test_failed_serialisation_cleans_temporary_file(
    tmp_path: Path,
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    with patch(
        "za_fuel_pipeline.validation.cpi_reporting.json.dump",
        side_effect=TypeError("Serialisation failed."),
    ):
        with pytest.raises(
            TypeError,
            match="Serialisation failed",
        ):
            save_cpi_validation_report(
                quality,
                coverage,
                lineage,
                tmp_path,
            )

    assert not list(tmp_path.iterdir())
