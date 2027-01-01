from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

from za_fuel_pipeline.transform.cpi_series import (
    ALLOWED_GROUPS,
    EXPECTED_METADATA,
    SERIES_ID_PATTERN,
    SOURCE_ID_PATTERN,
    CpiSeries,
    CpiSeriesRegistry,
)

INDEX_UNIT = "index_points"

CLASSIFICATION_FIELDS = (
    "series_name",
    "series_group",
    "source_series_id",
    "source_category",
    "geography",
    "measurement_type",
    "index_base_period",
    "frequency",
)

FIELD_LENGTHS = {
    "series_id": 100,
    "series_name": 200,
    "series_group": 50,
    "source_series_id": 50,
    "source_category": 255,
    "publication_code": 20,
    "geography": 100,
    "measurement_type": 30,
    "index_base_period": 50,
    "frequency": 20,
    "index_unit": 30,
}


@dataclass(frozen=True)
class CpiSeriesDimensionRecord:
    """Validated CPI series dimension record."""

    series_id: str
    series_name: str
    series_group: str
    source_series_id: str
    source_category: str
    publication_code: str
    geography: str
    measurement_type: str
    index_base_period: str
    frequency: str
    index_unit: str

    @property
    def business_key(self) -> str:
        """Return the internal series identifier."""
        return self.series_id

    @property
    def source_selector(
        self,
    ) -> tuple[str, str, str, str, str, str, str]:
        """Return the composite source identification key."""
        return (
            self.publication_code,
            self.source_series_id,
            self.source_category,
            self.geography,
            self.measurement_type,
            self.index_base_period,
            self.frequency,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return values suitable for database insertion."""
        return asdict(self)


@dataclass(frozen=True)
class CpiSeriesReconciliationReport:
    """Summary of Silver CPI classification reconciliation."""

    total_observations: int
    dimension_series_count: int
    observed_series_count: int
    observations_by_series: dict[str, int]
    missing_series: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """Return whether all dimension series are represented."""
        return (
            self.total_observations > 0
            and self.dimension_series_count > 0
            and not self.missing_series
            and self.observed_series_count == self.dimension_series_count
            and len(self.observations_by_series) == self.observed_series_count
            and all(count > 0 for count in self.observations_by_series.values())
            and sum(self.observations_by_series.values()) == self.total_observations
        )


def validate_text(
    value: str,
    field_name: str,
    max_length: int,
) -> None:
    """Validate text against database storage requirements."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be nonempty text.")

    if value != value.strip():
        raise ValueError(f"{field_name} contains surrounding whitespace.")

    if "\x00" in value:
        raise ValueError(f"{field_name} contains a null character.")

    if len(value) > max_length:
        raise ValueError(f"{field_name} exceeds {max_length} characters.")


def validate_cpi_series_record(
    record: CpiSeriesDimensionRecord,
) -> None:
    """Validate an individual CPI dimension record."""

    for field_name, max_length in FIELD_LENGTHS.items():
        validate_text(
            getattr(record, field_name),
            field_name,
            max_length,
        )

    if SERIES_ID_PATTERN.fullmatch(record.series_id) is None:
        raise ValueError(f"Invalid internal CPI series ID: {record.series_id}.")

    if SOURCE_ID_PATTERN.fullmatch(record.source_series_id) is None:
        raise ValueError(f"Invalid source CPI series ID: {record.source_series_id}.")

    if record.series_group not in ALLOWED_GROUPS:
        raise ValueError(f"Unsupported CPI series group: {record.series_group}.")

    for field_name in (
        "publication_code",
        "geography",
        "measurement_type",
        "index_base_period",
        "frequency",
    ):
        actual = getattr(record, field_name)
        expected = EXPECTED_METADATA[field_name]

        if actual != expected:
            raise ValueError(
                f"Invalid CPI metadata: {field_name}. "
                f"Expected {expected!r}, received {actual!r}."
            )

    if record.index_unit != INDEX_UNIT:
        raise ValueError(f"Unsupported CPI index unit: {record.index_unit}.")


def build_cpi_series_record(
    definition: CpiSeries,
    registry: CpiSeriesRegistry,
) -> CpiSeriesDimensionRecord:
    """Convert a registry definition into a dimension record."""

    record = CpiSeriesDimensionRecord(
        series_id=definition.series_id,
        series_name=definition.name,
        series_group=definition.group,
        source_series_id=definition.source_series_id,
        source_category=definition.source_category,
        publication_code=registry.publication_code,
        geography=registry.geography,
        measurement_type=registry.measurement_type,
        index_base_period=registry.index_base_period,
        frequency=registry.frequency,
        index_unit=INDEX_UNIT,
    )

    validate_cpi_series_record(record)

    return record


def validate_cpi_series_dimension(
    records: Iterable[CpiSeriesDimensionRecord],
) -> None:
    """Validate dimension records and enforce unique keys."""

    business_keys: set[str] = set()

    source_selectors: set[tuple[str, str, str, str, str, str, str]] = set()

    for record in records:
        validate_cpi_series_record(record)

        if record.business_key in business_keys:
            raise ValueError(f"Duplicate CPI series ID: {record.business_key}.")

        if record.source_selector in source_selectors:
            raise ValueError(
                f"Duplicate CPI source selector: {record.source_selector}."
            )

        business_keys.add(record.business_key)
        source_selectors.add(record.source_selector)

    if not business_keys:
        raise ValueError("CPI series dimension must not be empty.")


def generate_cpi_series_dimension(
    registry: CpiSeriesRegistry,
) -> list[CpiSeriesDimensionRecord]:
    """Generate validated dimension records from the registry."""

    records = [
        build_cpi_series_record(definition, registry) for definition in registry.series
    ]

    validate_cpi_series_dimension(records)

    return sorted(
        records,
        key=lambda record: record.business_key,
    )


def build_cpi_series_lookup(
    records: Iterable[CpiSeriesDimensionRecord],
) -> dict[str, CpiSeriesDimensionRecord]:
    """Build a validated lookup using internal series IDs."""

    materialized = list(records)

    validate_cpi_series_dimension(materialized)

    return {record.business_key: record for record in materialized}


def reconcile_cpi_observation(
    observation: Mapping[str, Any],
    lookup: Mapping[str, CpiSeriesDimensionRecord],
) -> str:
    """Reconcile a Silver observation with its dimension record."""

    series_id = observation.get("series_id")

    if not isinstance(series_id, str) or not series_id.strip():
        raise ValueError("CPI observation has no series ID.")

    if series_id not in lookup:
        raise ValueError(f"Unknown CPI series: {series_id}.")

    record = lookup[series_id]

    for field_name in CLASSIFICATION_FIELDS:
        expected = getattr(record, field_name)
        actual = observation.get(field_name)

        if actual != expected:
            raise ValueError(
                f"CPI classification mismatch for {series_id}: "
                f"{field_name}. "
                f"Expected {expected!r}, received {actual!r}."
            )

    return series_id


def reconcile_cpi_series(
    observations: Iterable[Mapping[str, Any]],
    records: Iterable[CpiSeriesDimensionRecord],
) -> CpiSeriesReconciliationReport:
    """Reconcile Silver observations against the CPI dimension."""

    lookup = build_cpi_series_lookup(records)

    counts: Counter[str] = Counter()

    for observation in observations:
        series_id = reconcile_cpi_observation(
            observation,
            lookup,
        )

        counts[series_id] += 1

    missing_series = tuple(sorted(set(lookup) - set(counts)))

    return CpiSeriesReconciliationReport(
        total_observations=sum(counts.values()),
        dimension_series_count=len(lookup),
        observed_series_count=len(counts),
        observations_by_series=dict(sorted(counts.items())),
        missing_series=missing_series,
    )


def enforce_cpi_series_reconciliation(
    report: CpiSeriesReconciliationReport,
) -> None:
    """Reject unsuccessful CPI series reconciliation."""

    if not report.passed:
        raise ValueError(
            "CPI series reconciliation failed. "
            f"Observations: {report.total_observations}. "
            f"Missing series: {report.missing_series}."
        )
