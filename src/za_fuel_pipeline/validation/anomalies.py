"""Detect unusual movements in historical fuel prices."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.fuel_quality import QualityIssue

DEFAULT_CHANGE_THRESHOLD = Decimal("20")

REGIONAL_PAIRS: tuple[tuple[str, str], ...] = (
    ("petrol_95_inland", "petrol_95_coastal"),
    ("diesel_500ppm_inland", "diesel_500ppm_coastal"),
    ("paraffin_inland", "paraffin_coastal"),
)


def is_consecutive_month(
    previous: date,
    current: date,
) -> bool:
    """Check whether two dates represent consecutive months."""

    previous_index = previous.year * 12 + previous.month
    current_index = current.year * 12 + current.month

    return current_index - previous_index == 1


def calculate_percentage_change(
    previous: Decimal,
    current: Decimal,
) -> Decimal:
    """Calculate percentage change between two prices."""

    if not previous.is_finite() or not current.is_finite():
        raise ValueError("Prices must be finite.")

    if previous <= 0 or current <= 0:
        raise ValueError("Prices must be greater than zero.")

    return (current - previous) / previous * Decimal("100")


def detect_monthly_anomalies(
    records: list[FuelPriceRecord],
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
) -> list[QualityIssue]:
    """Flag unusually large month-on-month price movements."""

    if not threshold.is_finite() or threshold <= 0:
        raise ValueError("Anomaly threshold must be finite and positive.")

    issues: list[QualityIssue] = []

    grouped: dict[str, list[FuelPriceRecord]] = defaultdict(list)

    for record in records:
        grouped[record.series_id].append(record)

    for series_id, series_records in sorted(grouped.items()):
        ordered = sorted(
            series_records,
            key=lambda record: record.price_date,
        )

        for previous, current in zip(ordered, ordered[1:], strict=False):
            if not is_consecutive_month(
                previous.price_date,
                current.price_date,
            ):
                continue

            if previous.is_missing or current.is_missing:
                continue

            previous_price = previous.price_zar_per_litre
            current_price = current.price_zar_per_litre

            if previous_price is None or current_price is None:
                continue

            change = calculate_percentage_change(
                previous_price,
                current_price,
            )

            if abs(change) >= threshold:
                issues.append(
                    QualityIssue(
                        rule="unusual_monthly_change",
                        severity="warning",
                        message=(
                            f"Price changed by {change:+.2f}% "
                            f"from R{previous_price}/L "
                            f"to R{current_price}/L."
                        ),
                        price_date=current.price_date,
                        series_id=series_id,
                    )
                )

    return issues


def detect_regional_anomalies(
    records: list[FuelPriceRecord],
) -> list[QualityIssue]:
    """Flag coastal prices exceeding comparable inland prices."""

    issues: list[QualityIssue] = []

    monthly_records: dict[date, dict[str, FuelPriceRecord]] = defaultdict(dict)

    for record in records:
        monthly_records[record.price_date][record.series_id] = record

    for price_date, series_records in sorted(monthly_records.items()):
        for inland_id, coastal_id in REGIONAL_PAIRS:
            inland = series_records.get(inland_id)
            coastal = series_records.get(coastal_id)

            if inland is None or coastal is None:
                continue

            if inland.is_missing or coastal.is_missing:
                continue

            inland_price = inland.price_zar_per_litre
            coastal_price = coastal.price_zar_per_litre

            if inland_price is None or coastal_price is None:
                continue

            if coastal_price > inland_price:
                difference = coastal_price - inland_price

                issues.append(
                    QualityIssue(
                        rule="regional_price_inversion",
                        severity="warning",
                        message=(
                            f"Coastal price R{coastal_price}/L "
                            f"exceeds inland price "
                            f"R{inland_price}/L "
                            f"by R{difference:.5f}/L."
                        ),
                        price_date=price_date,
                        series_id=coastal_id,
                    )
                )

    return issues


def detect_anomalies(
    records: list[FuelPriceRecord],
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
) -> list[QualityIssue]:
    """Run all historical fuel-price anomaly checks."""

    issues = detect_monthly_anomalies(records, threshold)
    issues.extend(detect_regional_anomalies(records))

    return sorted(
        issues,
        key=lambda issue: (
            issue.price_date or date.min,
            issue.series_id or "",
            issue.rule,
        ),
    )
