import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import CpiSeriesRegistry

DEFAULT_CONFIG = Path("config/cpi_coverage.json")
SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class CpiCoverageConfig:
    """Define the required CPI historical coverage."""

    first_period: date
    last_period: date
    allow_missing_indices: bool


@dataclass(frozen=True)
class CpiCoverageReport:
    """Summarise CPI historical coverage."""

    expected_series: int
    expected_periods: int
    expected_records: int
    actual_records: int
    unique_records: int
    missing_keys: tuple[tuple[date, str], ...]
    unexpected_keys: tuple[tuple[date, str], ...]
    duplicate_keys: tuple[tuple[date, str], ...]
    missing_index_keys: tuple[tuple[date, str], ...]
    allow_missing_indices: bool

    @property
    def passed(self) -> bool:
        """Determine whether historical coverage is acceptable."""

        return (
            not self.missing_keys
            and not self.unexpected_keys
            and not self.duplicate_keys
            and (self.allow_missing_indices or not self.missing_index_keys)
        )

    @property
    def coverage_percentage(self) -> float:
        """Return the percentage of expected keys present."""

        if self.expected_records == 0:
            return 0.0

        covered = self.expected_records - len(self.missing_keys)

        return covered / self.expected_records * 100


def parse_coverage_period(
    value: Any,
    field: str,
) -> date:
    """Parse and validate a configured monthly period."""

    if not isinstance(value, str):
        raise ValueError(f"Invalid CPI coverage period: {field}.")

    try:
        period = date.fromisoformat(value)

    except ValueError as exc:
        raise ValueError(f"Invalid CPI coverage period: {field}.") from exc

    if period.isoformat() != value or period.day != 1:
        raise ValueError(f"{field} must use YYYY-MM-01 format.")

    return period


def load_cpi_coverage_config(
    config_path: Path = DEFAULT_CONFIG,
) -> CpiCoverageConfig:
    """Load and validate CPI coverage configuration."""

    with config_path.open(encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("CPI coverage configuration must be a JSON object.")

    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported CPI coverage schema version.")

    if data.get("dataset") != "inflation":
        raise ValueError("Invalid CPI coverage dataset.")

    first_period = parse_coverage_period(
        data.get("first_period"),
        "first_period",
    )

    last_period = parse_coverage_period(
        data.get("last_period"),
        "last_period",
    )

    if first_period > last_period:
        raise ValueError("First CPI period cannot follow the last period.")

    allow_missing = data.get("allow_missing_indices")

    if type(allow_missing) is not bool:
        raise ValueError("allow_missing_indices must be a boolean.")

    return CpiCoverageConfig(
        first_period=first_period,
        last_period=last_period,
        allow_missing_indices=allow_missing,
    )


def generate_monthly_periods(
    first_period: date,
    last_period: date,
) -> tuple[date, ...]:
    """Generate consecutive monthly observation dates."""

    if first_period.day != 1 or last_period.day != 1:
        raise ValueError("Coverage periods must start on the first day of a month.")

    if first_period > last_period:
        raise ValueError("First CPI period cannot follow the last period.")

    periods: list[date] = []

    current = first_period

    while True:
        periods.append(current)

        if current == last_period:
            break

        if current.month == 12:
            current = date(
                current.year + 1,
                1,
                1,
            )
        else:
            current = date(
                current.year,
                current.month + 1,
                1,
            )

    return tuple(periods)


def build_expected_keys(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> set[tuple[date, str]]:
    """Build all expected observation primary keys."""

    series_ids = [definition.series_id for definition in registry.series]

    if not series_ids:
        raise ValueError("CPI registry contains no series.")

    if len(series_ids) != len(set(series_ids)):
        raise ValueError("Duplicate CPI series IDs in registry.")

    periods = generate_monthly_periods(
        config.first_period,
        config.last_period,
    )

    return {(period, series_id) for period in periods for series_id in series_ids}


def validate_cpi_coverage(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> CpiCoverageReport:
    """Validate dataset-wide historical coverage."""

    expected_keys = build_expected_keys(
        registry,
        config,
    )

    key_counts = Counter(record.primary_key for record in records)

    actual_keys = set(key_counts)

    missing_keys = expected_keys - actual_keys

    unexpected_keys = actual_keys - expected_keys

    duplicate_keys = {key for key, count in key_counts.items() if count > 1}

    missing_index_keys = {
        record.primary_key
        for record in records
        if record.is_missing or record.index_value is None
    }

    periods = generate_monthly_periods(
        config.first_period,
        config.last_period,
    )

    return CpiCoverageReport(
        expected_series=len(registry.series),
        expected_periods=len(periods),
        expected_records=len(expected_keys),
        actual_records=len(records),
        unique_records=len(actual_keys),
        missing_keys=tuple(sorted(missing_keys)),
        unexpected_keys=tuple(sorted(unexpected_keys)),
        duplicate_keys=tuple(sorted(duplicate_keys)),
        missing_index_keys=tuple(sorted(missing_index_keys)),
        allow_missing_indices=(config.allow_missing_indices),
    )


def enforce_cpi_coverage(
    report: CpiCoverageReport,
) -> None:
    """Reject datasets that fail historical coverage."""

    if report.passed:
        return

    failures: list[str] = []

    if report.missing_keys:
        failures.append(f"Missing observation keys: {len(report.missing_keys)}")

    if report.unexpected_keys:
        failures.append(f"Unexpected observation keys: {len(report.unexpected_keys)}")

    if report.duplicate_keys:
        failures.append(f"Duplicate observation keys: {len(report.duplicate_keys)}")

    if report.missing_index_keys and not report.allow_missing_indices:
        failures.append(f"Missing CPI indices: {len(report.missing_index_keys)}")

    raise ValueError("CPI coverage validation failed: " + "; ".join(failures))
