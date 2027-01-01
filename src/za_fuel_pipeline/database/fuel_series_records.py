from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

from za_fuel_pipeline.database.source_records import validate_text
from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    FuelSeries,
)

FUEL_GRADES = {
    "petrol": frozenset({"93", "95"}),
    "diesel": frozenset({"50ppm", "500ppm"}),
    "paraffin": frozenset({"illuminating"}),
}

FUEL_PRICE_BASES = {
    "petrol": frozenset({"retail"}),
    "diesel": frozenset({"wholesale"}),
    "paraffin": frozenset({"retail", "wholesale", "unverified"}),
}

SUPPORTED_REGIONS = frozenset({"inland", "coastal"})

CLASSIFICATION_FIELDS = (
    "fuel_type",
    "fuel_grade",
    "region",
    "price_basis",
)


@dataclass(frozen=True)
class FuelSeriesDimensionRecord:
    """Represent a standardized warehouse fuel series."""

    series_id: str
    series_name: str
    fuel_type: str
    fuel_grade: str
    region: str
    price_basis: str
    currency: str = "ZAR"
    price_unit: str = "litre"
    frequency: str = "monthly"

    @property
    def business_key(self) -> str:
        """Return the unique fuel series identifier."""

        return self.series_id

    @property
    def classification_key(
        self,
    ) -> tuple[str, str, str, str]:
        """Return the unique fuel classification."""

        return (
            self.fuel_type,
            self.fuel_grade,
            self.region,
            self.price_basis,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return database-compatible insertion values."""

        return asdict(self)


@dataclass(frozen=True)
class FuelSeriesReconciliationReport:
    """Summarize reconciliation against Silver observations."""

    total_observations: int
    dimension_series_count: int
    observed_series_count: int
    observations_by_series: dict[str, int]
    missing_series: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """Return whether every dimension series is represented."""

        return (
            self.total_observations > 0
            and not self.missing_series
            and self.dimension_series_count == self.observed_series_count
        )


def generate_series_name(series: FuelSeries) -> str:
    """Generate a human-readable fuel series name."""

    region = series.region.capitalize()

    if series.fuel_type == "petrol":
        return f"Petrol {series.fuel_grade} - {region}"

    if series.fuel_type == "diesel":
        return f"Diesel {series.fuel_grade} - {region}"

    if series.fuel_type == "paraffin":
        return f"Illuminating Paraffin - {region}"

    raise ValueError(f"Unsupported fuel type: {series.fuel_type}.")


def validate_fuel_series_record(
    record: FuelSeriesDimensionRecord,
) -> None:
    """Validate a complete fuel series dimension record."""

    validate_text(record.series_id, "series_id", 100)
    validate_text(record.series_name, "series_name", 150)
    validate_text(record.fuel_type, "fuel_type", 20)
    validate_text(record.fuel_grade, "fuel_grade", 30)
    validate_text(record.region, "region", 20)
    validate_text(record.price_basis, "price_basis", 20)
    validate_text(record.currency, "currency", 3)
    validate_text(record.price_unit, "price_unit", 20)
    validate_text(record.frequency, "frequency", 20)

    if record.fuel_type not in FUEL_GRADES:
        raise ValueError(f"Unsupported fuel type: {record.fuel_type}.")

    if record.fuel_grade not in FUEL_GRADES[record.fuel_type]:
        raise ValueError(
            f"Invalid fuel grade {record.fuel_grade} for {record.fuel_type}."
        )

    if record.region not in SUPPORTED_REGIONS:
        raise ValueError(f"Unsupported region: {record.region}.")

    if record.price_basis not in FUEL_PRICE_BASES[record.fuel_type]:
        raise ValueError(
            f"Invalid price basis {record.price_basis} for {record.fuel_type}."
        )

    if record.currency != "ZAR":
        raise ValueError("Fuel currency must be ZAR.")

    if record.price_unit != "litre":
        raise ValueError("Fuel price unit must be litre.")

    if record.frequency != "monthly":
        raise ValueError("Fuel frequency must be monthly.")


def build_fuel_series_record(
    series: FuelSeries,
) -> FuelSeriesDimensionRecord:
    """Build a validated dimension record from a fuel definition."""

    record = FuelSeriesDimensionRecord(
        series_id=series.series_id,
        series_name=generate_series_name(series),
        fuel_type=series.fuel_type,
        fuel_grade=series.fuel_grade,
        region=series.region,
        price_basis=series.price_basis,
    )

    validate_fuel_series_record(record)

    return record


def validate_fuel_series_dimension(
    records: Iterable[FuelSeriesDimensionRecord],
) -> None:
    """Validate dimension records and business key uniqueness."""

    seen_ids: set[str] = set()

    seen_classifications: set[tuple[str, str, str, str]] = set()

    for record in records:
        validate_fuel_series_record(record)

        if record.business_key in seen_ids:
            raise ValueError(f"Duplicate fuel series ID: {record.series_id}.")

        if record.classification_key in seen_classifications:
            raise ValueError(
                f"Duplicate fuel classification: {record.classification_key}."
            )

        seen_ids.add(record.business_key)
        seen_classifications.add(record.classification_key)

    if not seen_ids:
        raise ValueError("Fuel series dimension must not be empty.")


def generate_fuel_series_dimension(
    definitions: Iterable[FuelSeries] = FUEL_SERIES,
) -> list[FuelSeriesDimensionRecord]:
    """Generate deterministic fuel series dimension records."""

    records = [build_fuel_series_record(series) for series in definitions]

    validate_fuel_series_dimension(records)

    return sorted(
        records,
        key=lambda record: record.series_id,
    )


def build_fuel_series_lookup(
    records: Iterable[FuelSeriesDimensionRecord],
) -> dict[str, FuelSeriesDimensionRecord]:
    """Build a validated lookup indexed by series ID."""

    materialized = list(records)

    validate_fuel_series_dimension(materialized)

    return {record.series_id: record for record in materialized}


def reconcile_fuel_observation(
    observation: Mapping[str, Any],
    lookup: Mapping[str, FuelSeriesDimensionRecord],
) -> str:
    """Validate an observation against its dimension record."""

    series_id = observation.get("series_id")

    if not isinstance(series_id, str) or not series_id:
        raise ValueError("Fuel observation has no series ID.")

    record = lookup.get(series_id)

    if record is None:
        raise ValueError(f"Unknown fuel series: {series_id}.")

    for field_name in CLASSIFICATION_FIELDS:
        expected = getattr(record, field_name)
        actual = observation.get(field_name)

        if actual != expected:
            raise ValueError(
                f"Fuel classification mismatch for {series_id}: "
                f"{field_name}. Expected {expected!r}, "
                f"received {actual!r}."
            )

    return series_id


def reconcile_fuel_series(
    observations: Iterable[Mapping[str, Any]],
    records: Iterable[FuelSeriesDimensionRecord],
) -> FuelSeriesReconciliationReport:
    """Reconcile Silver observations with the fuel dimension."""

    lookup = build_fuel_series_lookup(records)

    counts: Counter[str] = Counter()

    for observation in observations:
        series_id = reconcile_fuel_observation(
            observation,
            lookup,
        )

        counts[series_id] += 1

    missing_series = tuple(sorted(set(lookup) - set(counts)))

    return FuelSeriesReconciliationReport(
        total_observations=sum(counts.values()),
        dimension_series_count=len(lookup),
        observed_series_count=len(counts),
        observations_by_series=dict(sorted(counts.items())),
        missing_series=missing_series,
    )


def enforce_fuel_series_reconciliation(
    report: FuelSeriesReconciliationReport,
) -> None:
    """Reject incomplete fuel series reconciliation."""

    if not report.passed:
        raise ValueError(
            "Fuel series reconciliation failed. "
            f"Observations: {report.total_observations}. "
            f"Missing series: {report.missing_series}."
        )
