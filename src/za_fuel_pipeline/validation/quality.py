from dataclasses import replace
from decimal import Decimal

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.anomalies import (
    DEFAULT_CHANGE_THRESHOLD,
    detect_anomalies,
)
from za_fuel_pipeline.validation.fuel_quality import (
    QualityReport,
    validate_fuel_prices,
)


def run_quality_checks(
    records: list[FuelPriceRecord],
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
) -> QualityReport:
    """Run structural validation followed by anomaly detection."""

    report = validate_fuel_prices(records)

    if not report.passed:
        return report

    anomalies = detect_anomalies(
        records,
        threshold=threshold,
    )

    return replace(
        report,
        issues=report.issues + tuple(anomalies),
    )
