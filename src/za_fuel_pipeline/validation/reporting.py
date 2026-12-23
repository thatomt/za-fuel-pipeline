import json
import logging
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from za_fuel_pipeline.validation.anomalies import (
    DEFAULT_CHANGE_THRESHOLD,
)
from za_fuel_pipeline.validation.fuel_quality import QualityReport

logger = logging.getLogger(__name__)

REPORT_SCHEMA_VERSION = "1.0"


def build_quality_report(
    report: QualityReport,
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
) -> dict[str, Any]:
    """Convert a quality report into a JSON-compatible document."""

    findings_by_rule = Counter(issue.rule for issue in report.issues)

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "run_id": str(uuid4()),
        "generated_at": datetime.now(UTC).isoformat(),
        "dataset": "fuel_prices",
        "validation_passed": report.passed,
        "summary": {
            "total_records": report.total_records,
            "available_records": report.available_records,
            "missing_records": report.missing_records,
            "completeness_percentage": round(report.completeness, 2),
            "error_count": report.error_count,
            "warning_count": report.warning_count,
        },
        "configuration": {
            "monthly_change_threshold_percentage": str(threshold),
        },
        "findings_by_rule": dict(sorted(findings_by_rule.items())),
        "issues": [
            {
                "rule": issue.rule,
                "severity": issue.severity,
                "message": issue.message,
                "price_date": (
                    issue.price_date.isoformat()
                    if issue.price_date is not None
                    else None
                ),
                "series_id": issue.series_id,
            }
            for issue in report.issues
        ],
    }


def save_quality_report(
    report: QualityReport,
    output_dir: Path,
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
) -> Path:
    """Save a uniquely identified quality report to disk."""

    output_dir.mkdir(parents=True, exist_ok=True)

    document = build_quality_report(
        report,
        threshold=threshold,
    )

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")

    filename = f"fuel_quality_{timestamp}_{document['run_id']}.json"

    output_path = output_dir / filename
    temporary_path = output_path.with_suffix(".json.part")

    try:
        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(
                document,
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
        "Quality report saved to %s",
        output_path,
    )

    return output_path
