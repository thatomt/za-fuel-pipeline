import json
import logging
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from za_fuel_pipeline.transform.inflation import (
    DEFAULT_DECIMAL_PLACES,
    validate_decimal_places,
)
from za_fuel_pipeline.validation.cpi_coverage import (
    CpiCoverageReport,
)
from za_fuel_pipeline.validation.cpi_lineage import (
    CpiLineageReport,
)
from za_fuel_pipeline.validation.cpi_quality import (
    CpiQualityReport,
)

logger = logging.getLogger(__name__)

REPORT_SCHEMA_VERSION = "1.0"

DEFAULT_REPORT_DIR = Path("data/silver/inflation/reports")


def serialise_keys(
    keys: tuple[tuple[date, str], ...],
) -> list[dict[str, str]]:
    """Convert observation keys into JSON-compatible objects."""

    return [
        {
            "observation_date": period.isoformat(),
            "series_id": series_id,
        }
        for period, series_id in keys
    ]


def build_data_quality_section(
    report: CpiQualityReport,
) -> dict[str, Any]:
    """Build the CPI data quality report section."""

    findings = Counter(issue.rule for issue in report.issues)

    return {
        "passed": report.passed,
        "total_records": report.total_records,
        "available_indices": report.available_indices,
        "missing_indices": report.missing_indices,
        "available_mom_rates": report.available_mom_rates,
        "available_yoy_rates": report.available_yoy_rates,
        "index_completeness_percentage": round(
            report.index_completeness,
            2,
        ),
        "mom_completeness_percentage": round(
            report.mom_completeness,
            2,
        ),
        "yoy_completeness_percentage": round(
            report.yoy_completeness,
            2,
        ),
        "error_count": report.error_count,
        "warning_count": report.warning_count,
        "findings_by_rule": dict(sorted(findings.items())),
        "issues": [
            {
                "rule": issue.rule,
                "severity": issue.severity,
                "message": issue.message,
                "observation_date": (
                    issue.observation_date.isoformat()
                    if issue.observation_date is not None
                    else None
                ),
                "series_id": issue.series_id,
            }
            for issue in report.issues
        ],
    }


def build_coverage_section(
    report: CpiCoverageReport,
) -> dict[str, Any]:
    """Build the historical coverage report section."""

    return {
        "passed": report.passed,
        "expected_series": report.expected_series,
        "expected_periods": report.expected_periods,
        "expected_records": report.expected_records,
        "actual_records": report.actual_records,
        "unique_records": report.unique_records,
        "coverage_percentage": round(
            report.coverage_percentage,
            2,
        ),
        "allow_missing_indices": (report.allow_missing_indices),
        "missing_key_count": len(report.missing_keys),
        "unexpected_key_count": len(report.unexpected_keys),
        "duplicate_key_count": len(report.duplicate_keys),
        "missing_index_count": len(report.missing_index_keys),
        "missing_keys": serialise_keys(report.missing_keys),
        "unexpected_keys": serialise_keys(report.unexpected_keys),
        "duplicate_keys": serialise_keys(report.duplicate_keys),
        "missing_index_keys": serialise_keys(report.missing_index_keys),
    }


def build_lineage_section(
    report: CpiLineageReport,
) -> dict[str, Any]:
    """Build the source lineage report section."""

    findings = Counter(issue.rule for issue in report.issues)

    return {
        "passed": report.passed,
        "dataset_id": report.dataset_id,
        "source_sha256": report.source_sha256,
        "archive_verified": report.archive_verified,
        "bronze_verified": report.bronze_verified,
        "total_records": report.total_records,
        "reconciled_records": report.reconciled_records,
        "reconciliation_percentage": round(
            report.reconciliation_percentage,
            2,
        ),
        "error_count": report.error_count,
        "findings_by_rule": dict(sorted(findings.items())),
        "issues": [
            {
                "rule": issue.rule,
                "message": issue.message,
                "observation_date": (
                    issue.observation_date.isoformat()
                    if issue.observation_date is not None
                    else None
                ),
                "series_id": issue.series_id,
            }
            for issue in report.issues
        ],
    }


def validate_report_consistency(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
) -> None:
    """Ensure validation reports agree on record counts."""

    record_counts = {
        quality.total_records,
        coverage.actual_records,
        lineage.total_records,
    }

    if len(record_counts) != 1:
        raise ValueError("CPI validation report record counts do not match.")


def build_cpi_validation_report(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> dict[str, Any]:
    """Build a consolidated CPI Silver validation report."""

    validate_decimal_places(decimal_places)

    validate_report_consistency(
        quality,
        coverage,
        lineage,
    )

    validation_passed = quality.passed and coverage.passed and lineage.passed

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "run_id": str(uuid4()),
        "generated_at": datetime.now(UTC).isoformat(),
        "dataset": "inflation",
        "layer": "silver",
        "provider": "Statistics South Africa",
        "validation_passed": validation_passed,
        "summary": {
            "total_records": quality.total_records,
            "available_indices": quality.available_indices,
            "missing_indices": quality.missing_indices,
            "available_mom_rates": quality.available_mom_rates,
            "available_yoy_rates": quality.available_yoy_rates,
            "historical_coverage_percentage": round(
                coverage.coverage_percentage,
                2,
            ),
            "source_reconciliation_percentage": round(
                lineage.reconciliation_percentage,
                2,
            ),
            "data_quality_passed": quality.passed,
            "historical_coverage_passed": coverage.passed,
            "source_lineage_passed": lineage.passed,
        },
        "configuration": {
            "inflation_decimal_places": decimal_places,
            "inflation_rate_method": ("Calculated from published CPI indices"),
            "allow_missing_indices": (coverage.allow_missing_indices),
        },
        "data_quality": build_data_quality_section(quality),
        "historical_coverage": build_coverage_section(coverage),
        "source_lineage": build_lineage_section(lineage),
    }


def save_cpi_validation_report(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    output_dir: Path = DEFAULT_REPORT_DIR,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> Path:
    """Persist a consolidated CPI validation report."""

    data = build_cpi_validation_report(
        quality,
        coverage,
        lineage,
        decimal_places,
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")

    output_path = output_dir / (f"cpi_validation_{timestamp}_{data['run_id']}.json")

    temporary_path = output_path.with_suffix(".json.part")

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                data,
                file,
                indent=4,
                ensure_ascii=False,
                allow_nan=False,
            )

            file.write("\n")

        temporary_path.replace(output_path)

    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    logger.info(
        "CPI validation report saved: %s",
        output_path,
    )

    return output_path
