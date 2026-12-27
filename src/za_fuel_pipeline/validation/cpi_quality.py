import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal
from urllib.parse import urlparse

from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeriesRegistry,
)
from za_fuel_pipeline.transform.inflation import (
    DEFAULT_DECIMAL_PLACES,
    shift_months,
    validate_decimal_places,
)

SHA256_PATTERN = re.compile(r"[a-fA-F0-9]{64}")


@dataclass(frozen=True)
class CpiQualityIssue:
    """Represent a CPI data quality finding."""

    rule: str
    severity: Literal["error", "warning"]
    message: str
    observation_date: date | None = None
    series_id: str | None = None


@dataclass(frozen=True)
class CpiQualityReport:
    """Summarise CPI data quality validation results."""

    total_records: int
    available_indices: int
    missing_indices: int
    available_mom_rates: int
    available_yoy_rates: int
    issues: tuple[CpiQualityIssue, ...]

    @property
    def error_count(self) -> int:
        """Return the number of validation errors."""

        return sum(issue.severity == "error" for issue in self.issues)

    @property
    def warning_count(self) -> int:
        """Return the number of validation warnings."""

        return sum(issue.severity == "warning" for issue in self.issues)

    @property
    def passed(self) -> bool:
        """Indicate whether validation passed."""

        return self.error_count == 0

    @property
    def index_completeness(self) -> float:
        """Return CPI index completeness as a percentage."""

        if self.total_records == 0:
            return 0.0

        return self.available_indices / self.total_records * 100

    @property
    def mom_completeness(self) -> float:
        """Return monthly inflation availability."""

        if self.total_records == 0:
            return 0.0

        return self.available_mom_rates / self.total_records * 100

    @property
    def yoy_completeness(self) -> float:
        """Return annual inflation availability."""

        if self.total_records == 0:
            return 0.0

        return self.available_yoy_rates / self.total_records * 100


def create_issue(
    record: CpiObservation,
    rule: str,
    message: str,
    severity: Literal["error", "warning"] = "error",
) -> CpiQualityIssue:
    """Create a quality finding associated with an observation."""

    return CpiQualityIssue(
        rule=rule,
        severity=severity,
        message=message,
        observation_date=record.observation_date,
        series_id=record.series_id,
    )


def is_valid_index(
    value: Decimal | None,
) -> bool:
    """Check whether an index is finite and positive."""

    return isinstance(value, Decimal) and value.is_finite() and value > 0


def validate_temporal_fields(
    record: CpiObservation,
) -> list[CpiQualityIssue]:
    """Validate observation dates and source period metadata."""

    issues: list[CpiQualityIssue] = []

    if record.observation_date.day != 1:
        issues.append(
            create_issue(
                record,
                "invalid_observation_date",
                "Observation date must be the first day of a month.",
            )
        )

    if (
        record.year != record.observation_date.year
        or record.month != record.observation_date.month
    ):
        issues.append(
            create_issue(
                record,
                "inconsistent_observation_period",
                "Year and month do not match the observation date.",
            )
        )

    expected_header = (
        f"MO{record.observation_date.month:02d}{record.observation_date.year:04d}"
    )

    if record.source_period_header != expected_header:
        issues.append(
            create_issue(
                record,
                "invalid_source_period",
                f"Expected source period {expected_header}.",
            )
        )

    return issues


def validate_series_metadata(
    record: CpiObservation,
    registry: CpiSeriesRegistry,
) -> list[CpiQualityIssue]:
    """Check observation metadata against the CPI registry."""

    issues: list[CpiQualityIssue] = []

    definitions = {definition.series_id: definition for definition in registry.series}

    definition = definitions.get(record.series_id)

    if definition is None:
        return [
            create_issue(
                record,
                "unknown_series",
                f"Unregistered CPI series: {record.series_id}.",
            )
        ]

    expected_metadata = {
        "series_name": definition.name,
        "series_group": definition.group,
        "source_series_id": definition.source_series_id,
        "source_category": definition.source_category,
        "geography": registry.geography,
        "measurement_type": registry.measurement_type,
        "index_base_period": registry.index_base_period,
        "frequency": registry.frequency,
    }

    for field, expected in expected_metadata.items():
        actual = getattr(record, field)

        if actual != expected:
            issues.append(
                create_issue(
                    record,
                    "invalid_series_metadata",
                    f"{field}: expected {expected!r}, received {actual!r}.",
                )
            )

    return issues


def validate_index_fields(
    record: CpiObservation,
) -> list[CpiQualityIssue]:
    """Validate CPI indices and missing-value consistency."""

    issues: list[CpiQualityIssue] = []

    if record.is_missing:
        if record.index_value is not None or record.raw_index_value is not None:
            issues.append(
                create_issue(
                    record,
                    "inconsistent_missing_index",
                    "Missing observation contains index values.",
                )
            )
        else:
            issues.append(
                create_issue(
                    record,
                    "missing_index",
                    "CPI index is unavailable.",
                    severity="warning",
                )
            )

        return issues

    if not is_valid_index(record.index_value):
        issues.append(
            create_issue(
                record,
                "invalid_index",
                "CPI index must be a finite positive Decimal.",
            )
        )

        return issues

    raw_value = record.raw_index_value

    if not isinstance(raw_value, str) or not raw_value.strip():
        issues.append(
            create_issue(
                record,
                "missing_raw_index",
                "Available CPI index requires a raw source value.",
            )
        )

        return issues

    try:
        raw_index = Decimal(raw_value)

    except ArithmeticError:
        issues.append(
            create_issue(
                record,
                "invalid_raw_index",
                f"Invalid raw CPI index: {raw_value!r}.",
            )
        )

        return issues

    if not is_valid_index(raw_index) or raw_index != record.index_value:
        issues.append(
            create_issue(
                record,
                "raw_index_mismatch",
                "Raw CPI index does not match the normalised index.",
            )
        )

    return issues


def validate_source_lineage(
    record: CpiObservation,
) -> list[CpiQualityIssue]:
    """Validate required source lineage metadata."""

    issues: list[CpiQualityIssue] = []

    required_fields = (
        "source_dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
        "source_workbook",
        "source_worksheet",
        "source_start_period",
        "source_period_header",
    )

    for field in required_fields:
        value = getattr(record, field)

        if not isinstance(value, str) or not value.strip():
            issues.append(
                create_issue(
                    record,
                    "missing_source_lineage",
                    f"Missing required source field: {field}.",
                )
            )

    try:
        parsed_url = urlparse(record.source_url)

        valid_url = parsed_url.scheme == "https" and bool(parsed_url.hostname)

    except ValueError, TypeError, AttributeError:
        valid_url = False

    if not valid_url:
        issues.append(
            create_issue(
                record,
                "invalid_source_url",
                "Source URL must be a valid HTTPS URL.",
            )
        )

    if (
        not isinstance(record.source_sha256, str)
        or SHA256_PATTERN.fullmatch(record.source_sha256) is None
    ):
        issues.append(
            create_issue(
                record,
                "invalid_source_checksum",
                "Source checksum must contain 64 hexadecimal characters.",
            )
        )

    if type(record.source_row) is not int or record.source_row < 2:
        issues.append(
            create_issue(
                record,
                "invalid_source_row",
                "Source row must be an integer greater than one.",
            )
        )

    return issues


def validate_inflation_fields(
    record: CpiObservation,
) -> list[CpiQualityIssue]:
    """Validate the numerical properties of inflation rates."""

    issues: list[CpiQualityIssue] = []

    for field in (
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ):
        value = getattr(record, field)

        if value is None:
            continue

        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value < Decimal("-100")
        ):
            issues.append(
                create_issue(
                    record,
                    "invalid_inflation_rate",
                    f"Invalid inflation value in {field}: {value!r}.",
                )
            )

        if record.is_missing:
            issues.append(
                create_issue(
                    record,
                    "inflation_without_index",
                    f"{field} exists for a missing CPI index.",
                )
            )

    return issues


def calculate_expected_rate(
    current: CpiObservation,
    previous: CpiObservation | None,
    decimal_places: int,
) -> Decimal | None:
    """Independently calculate an expected inflation rate."""

    if previous is None:
        return None

    if current.is_missing or previous.is_missing:
        return None

    current_index = current.index_value
    previous_index = previous.index_value

    if (
        current_index is None
        or previous_index is None
        or not is_valid_index(current_index)
        or not is_valid_index(previous_index)
    ):
        return None

    with localcontext() as context:
        context.prec = 50
        context.rounding = ROUND_HALF_UP

        rate = (current_index - previous_index) * Decimal("100") / previous_index

        return rate.quantize(
            Decimal("1").scaleb(-decimal_places),
            rounding=ROUND_HALF_UP,
        )


def validate_inflation_accuracy(
    records: list[CpiObservation],
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> list[CpiQualityIssue]:
    """Check calculated rates against historical CPI indices."""

    validate_decimal_places(decimal_places)

    lookup = {record.primary_key: record for record in records}

    issues: list[CpiQualityIssue] = []

    comparisons = (
        ("mom_inflation_pct", -1),
        ("yoy_inflation_pct", -12),
    )

    for record in records:
        for field, offset in comparisons:
            previous_date = shift_months(
                record.observation_date,
                offset,
            )

            previous = lookup.get((previous_date, record.series_id))

            expected = calculate_expected_rate(
                record,
                previous,
                decimal_places,
            )

            actual = getattr(record, field)

            if actual != expected:
                issues.append(
                    create_issue(
                        record,
                        "inflation_calculation_mismatch",
                        f"{field}: expected {expected}, received {actual}.",
                    )
                )

    return issues


def validate_cpi_observations(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> CpiQualityReport:
    """Execute CPI Silver data quality validation."""

    validate_decimal_places(decimal_places)

    issues: list[CpiQualityIssue] = []

    if not records:
        issues.append(
            CpiQualityIssue(
                rule="empty_dataset",
                severity="error",
                message="CPI observation dataset is empty.",
            )
        )

    seen_keys: set[tuple[date, str]] = set()

    for record in records:
        key = record.primary_key

        if key in seen_keys:
            issues.append(
                create_issue(
                    record,
                    "duplicate_primary_key",
                    f"Duplicate observation primary key: {key}.",
                )
            )

        seen_keys.add(key)

        issues.extend(validate_temporal_fields(record))

        issues.extend(validate_series_metadata(record, registry))

        issues.extend(validate_index_fields(record))

        issues.extend(validate_source_lineage(record))

        issues.extend(validate_inflation_fields(record))

    # Only recalculate rates when structural validation passes.
    if not any(issue.severity == "error" for issue in issues):
        issues.extend(
            validate_inflation_accuracy(
                records,
                decimal_places,
            )
        )

    available_indices = sum(
        not record.is_missing and is_valid_index(record.index_value)
        for record in records
    )

    available_mom_rates = sum(
        record.mom_inflation_pct is not None for record in records
    )

    available_yoy_rates = sum(
        record.yoy_inflation_pct is not None for record in records
    )

    return CpiQualityReport(
        total_records=len(records),
        available_indices=available_indices,
        missing_indices=sum(record.is_missing for record in records),
        available_mom_rates=available_mom_rates,
        available_yoy_rates=available_yoy_rates,
        issues=tuple(issues),
    )
