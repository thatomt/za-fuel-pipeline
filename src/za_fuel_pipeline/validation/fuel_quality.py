from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    FuelPriceRecord,
)
from za_fuel_pipeline.transform.normalise import (
    cents_to_zar,
    normalise_price,
    normalise_region,
)

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class QualityIssue:
    """Represent an individual data quality finding."""

    rule: str
    severity: Severity
    message: str
    price_date: date | None = None
    series_id: str | None = None


@dataclass(frozen=True)
class QualityReport:
    """Summarise the quality of a fuel-price dataset."""

    total_records: int
    available_records: int
    missing_records: int
    issues: tuple[QualityIssue, ...]

    @property
    def error_count(self) -> int:
        return sum(issue.severity == "error" for issue in self.issues)

    @property
    def warning_count(self) -> int:
        return sum(issue.severity == "warning" for issue in self.issues)

    @property
    def passed(self) -> bool:
        return self.error_count == 0

    @property
    def completeness(self) -> float:
        if self.total_records == 0:
            return 0.0

        return self.available_records / self.total_records * 100


def validate_fuel_prices(
    records: list[FuelPriceRecord],
) -> QualityReport:
    """Validate the structure and consistency of fuel prices."""

    issues: list[QualityIssue] = []

    series_mapping = {series.series_id: series for series in FUEL_SERIES}

    expected_series = set(series_mapping)

    if not records:
        issues.append(
            QualityIssue(
                rule="empty_dataset",
                severity="error",
                message="The fuel-price dataset is empty.",
            )
        )

    keys = Counter((record.price_date, record.series_id) for record in records)

    for (price_date, series_id), count in keys.items():
        if count > 1:
            issues.append(
                QualityIssue(
                    rule="duplicate_record",
                    severity="error",
                    message=f"Found {count} records for the same key.",
                    price_date=price_date,
                    series_id=series_id,
                )
            )

    monthly_series: dict[date, set[str]] = defaultdict(set)

    for record in records:
        monthly_series[record.price_date].add(record.series_id)

        def add_issue(
            rule: str,
            message: str,
            severity: Severity = "error",
            *,
            current_record: FuelPriceRecord = record,
        ) -> None:
            issues.append(
                QualityIssue(
                    rule=rule,
                    severity=severity,
                    message=message,
                    price_date=current_record.price_date,
                    series_id=current_record.series_id,
                )
            )

        series = series_mapping.get(record.series_id)

        if series is None:
            add_issue(
                "unknown_series",
                "Unrecognised fuel-series identifier.",
            )

        elif (
            record.fuel_type != series.fuel_type
            or record.fuel_grade != series.fuel_grade
            or record.region != series.region
            or record.source_column != series.source_column
            or record.price_basis != series.price_basis
        ):
            add_issue(
                "series_mismatch",
                "Record attributes do not match the fuel series.",
            )

        if (
            record.price_date.year != record.year
            or record.price_date.month != record.month
            or record.price_date.day != 1
        ):
            add_issue(
                "invalid_date",
                "Reporting date is inconsistent.",
            )

        try:
            source_region = normalise_region(record.source_region)

            if source_region != record.region:
                add_issue(
                    "region_mismatch",
                    "Source and normalised regions do not match.",
                )

        except ValueError:
            add_issue(
                "invalid_source_region",
                "Unrecognised original region.",
            )

        if (
            not record.source_dataset_id.strip()
            or not record.source_file.strip()
            or not record.source_url.startswith("https://")
            or len(record.source_sha256) != 64
            or any(
                char not in "0123456789abcdef" for char in record.source_sha256.lower()
            )
            or record.source_page < 1
            or record.source_table < 1
            or not record.source_rows
            or any(row < 0 for row in record.source_rows)
        ):
            add_issue(
                "invalid_lineage",
                "Source lineage is incomplete or invalid.",
            )

        cents = record.price_cents_per_litre
        zar = record.price_zar_per_litre

        if record.is_missing:
            if cents is not None or zar is not None or record.raw_price is not None:
                add_issue(
                    "inconsistent_missing_price",
                    "Missing record contains price values.",
                )
            else:
                add_issue(
                    "missing_price",
                    "No price was available in the source.",
                    "warning",
                )

            continue

        if cents is None or zar is None:
            add_issue(
                "inconsistent_available_price",
                "Available record contains null prices.",
            )
            continue

        if not cents.is_finite() or not zar.is_finite():
            add_issue(
                "non_finite_price",
                "Price must be a finite decimal value.",
            )
            continue

        if cents <= Decimal("0") or zar <= Decimal("0"):
            add_issue(
                "non_positive_price",
                "Fuel prices must be greater than zero.",
            )

        if cents_to_zar(cents) != zar:
            add_issue(
                "currency_conversion_mismatch",
                "Rand price does not match cents conversion.",
            )

        try:
            raw_value = normalise_price(record.raw_price)

            if raw_value != cents:
                add_issue(
                    "raw_price_mismatch",
                    "Normalised price differs from the raw price.",
                )

        except ValueError:
            add_issue(
                "invalid_raw_price",
                "Original price cannot be normalised.",
            )

    # Validate that every represented month has all seven series.
    for price_date, actual_series in monthly_series.items():
        for series_id in sorted(expected_series - actual_series):
            issues.append(
                QualityIssue(
                    rule="missing_series_record",
                    severity="error",
                    message="Expected monthly series record is absent.",
                    price_date=price_date,
                    series_id=series_id,
                )
            )

    # Validate monthly continuity between the first and last dates.
    if monthly_series:
        current = min(monthly_series).replace(day=1)
        end = max(monthly_series).replace(day=1)

        while current <= end:
            if current not in monthly_series:
                issues.append(
                    QualityIssue(
                        rule="missing_month",
                        severity="error",
                        message="An entire monthly period is absent.",
                        price_date=current,
                    )
                )

            if current == end:
                break

            if current.month == 12:
                current = date(current.year + 1, 1, 1)
            else:
                current = date(
                    current.year,
                    current.month + 1,
                    1,
                )

    missing_records = sum(record.is_missing for record in records)

    return QualityReport(
        total_records=len(records),
        available_records=len(records) - missing_records,
        missing_records=missing_records,
        issues=tuple(issues),
    )
