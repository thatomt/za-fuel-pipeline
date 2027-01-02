from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

from za_fuel_pipeline.database.calendar import create_date_key
from za_fuel_pipeline.database.dimension_keys import (
    MAX_BIGINT,
    DimensionKeyLookup,
    validate_business_key,
    validate_surrogate_key,
)

INDEX_PRECISION = 18
INDEX_SCALE = 6

INFLATION_PRECISION = 24
INFLATION_SCALE = 10

SOURCE_FIELD_LENGTHS = {
    "source_start_period": 20,
    "source_workbook": 255,
    "source_worksheet": 100,
    "source_period_header": 8,
}


@dataclass(frozen=True)
class CpiObservationFactRecord:
    """Database-ready monthly CPI observation."""

    date_key: int
    cpi_series_key: int
    source_key: int
    raw_index_value: str | None
    index_value: Decimal | None
    mom_inflation_pct: Decimal | None
    yoy_inflation_pct: Decimal | None
    is_missing: bool
    source_description: str | None
    source_detail: str | None
    source_start_period: str
    source_workbook: str
    source_worksheet: str
    source_row: int
    source_period_header: str

    @property
    def business_key(self) -> tuple[int, int]:
        """Return the unique monthly observation key."""

        return self.date_key, self.cpi_series_key

    def to_dict(self) -> dict[str, Any]:
        """Return values suitable for database insertion."""

        return asdict(self)


@dataclass(frozen=True)
class CpiFactReconciliationReport:
    """Summarize CPI fact reconciliation results."""

    silver_records: int
    fact_records: int
    available_indices: int
    missing_indices: int
    available_mom_rates: int
    available_yoy_rates: int
    unique_business_keys: int

    @property
    def passed(self) -> bool:
        """Determine whether reconciliation totals are consistent."""

        return (
            self.silver_records > 0
            and self.silver_records == self.fact_records
            and self.fact_records == self.unique_business_keys
            and self.available_indices >= 0
            and self.missing_indices >= 0
            and (self.available_indices + self.missing_indices == self.fact_records)
            and 0 <= self.available_mom_rates <= self.available_indices
            and 0 <= self.available_yoy_rates <= self.available_indices
        )


def validate_cpi_decimal(
    value: Any,
    field_name: str,
    precision: int,
    scale: int,
    *,
    positive_only: bool = False,
) -> Decimal:
    """Validate exact numeric compatibility with PostgreSQL."""

    if not isinstance(value, Decimal):
        raise ValueError(f"{field_name} must be a Decimal.")

    if not value.is_finite():
        raise ValueError(f"{field_name} must be finite.")

    if positive_only and value <= 0:
        raise ValueError(f"{field_name} must be positive.")

    with localcontext() as context:
        context.prec = max(precision + 5, 28)

        limit = Decimal(10) ** (precision - scale)

        if abs(value) >= limit:
            raise ValueError(f"{field_name} exceeds database precision.")

        quantum = Decimal(1).scaleb(-scale)

        if value != value.quantize(quantum):
            raise ValueError(f"{field_name} exceeds database scale.")

    return value


def validate_index_value(value: Any) -> Decimal:
    """Validate a strictly positive CPI index."""

    return validate_cpi_decimal(
        value,
        "index_value",
        INDEX_PRECISION,
        INDEX_SCALE,
        positive_only=True,
    )


def validate_inflation_rate(
    value: Any,
    field_name: str,
) -> Decimal | None:
    """Validate an optional signed inflation rate."""

    if value is None:
        return None

    result = validate_cpi_decimal(
        value,
        field_name,
        INFLATION_PRECISION,
        INFLATION_SCALE,
    )

    if result <= Decimal("-100"):
        raise ValueError(f"{field_name} must be greater than -100 percent.")

    return result


def validate_raw_index(
    raw_value: Any,
    index_value: Decimal,
) -> None:
    """Verify that the raw index matches the normalized index."""

    if not isinstance(raw_value, str) or not raw_value.strip() or "\x00" in raw_value:
        raise ValueError("Available observation requires a valid raw index.")

    try:
        parsed_value = Decimal(raw_value.strip())
    except InvalidOperation as exc:
        raise ValueError("Raw CPI index is not numeric.") from exc

    if not parsed_value.is_finite():
        raise ValueError("Raw CPI index must be finite.")

    if parsed_value != index_value:
        raise ValueError("Raw CPI index does not match normalized index.")


def validate_optional_source_text(
    value: Any,
    field_name: str,
) -> None:
    """Validate nullable source text without altering its content."""

    if value is None:
        return

    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text or None.")

    if "\x00" in value:
        raise ValueError(f"{field_name} contains a null character.")


def validate_required_source_text(
    value: Any,
    field_name: str,
    maximum_length: int,
) -> str:
    """Validate required source metadata."""

    result = validate_business_key(
        value,
        field_name,
    )

    if len(result) > maximum_length:
        raise ValueError(f"{field_name} exceeds database length.")

    return result


def resolve_fact_date(date_key: int) -> date:
    """Convert a valid YYYYMM warehouse key into a date."""

    validate_surrogate_key(
        date_key,
        "date_key",
    )

    year, month = divmod(date_key, 100)

    if not 1900 <= year <= 2100:
        raise ValueError("Fact date key has an invalid year.")

    if not 1 <= month <= 12:
        raise ValueError("Fact date key has an invalid month.")

    return date(year, month, 1)


def validate_cpi_fact_record(
    record: CpiObservationFactRecord,
) -> None:
    """Validate a database-ready CPI fact record."""

    observation_date = resolve_fact_date(record.date_key)

    validate_surrogate_key(
        record.cpi_series_key,
        "cpi_series_key",
    )

    validate_surrogate_key(
        record.source_key,
        "source_key",
        MAX_BIGINT,
    )

    if type(record.is_missing) is not bool:
        raise ValueError("is_missing must be a boolean.")

    if record.is_missing:
        values = (
            record.raw_index_value,
            record.index_value,
            record.mom_inflation_pct,
            record.yoy_inflation_pct,
        )

        if any(value is not None for value in values):
            raise ValueError("Missing CPI observation contains numeric values.")

    else:
        index_value = validate_index_value(record.index_value)

        validate_raw_index(
            record.raw_index_value,
            index_value,
        )

        validate_inflation_rate(
            record.mom_inflation_pct,
            "mom_inflation_pct",
        )

        validate_inflation_rate(
            record.yoy_inflation_pct,
            "yoy_inflation_pct",
        )

    validate_optional_source_text(
        record.source_description,
        "source_description",
    )

    validate_optional_source_text(
        record.source_detail,
        "source_detail",
    )

    for field_name, maximum_length in SOURCE_FIELD_LENGTHS.items():
        validate_required_source_text(
            getattr(record, field_name),
            field_name,
            maximum_length,
        )

    validate_surrogate_key(
        record.source_row,
        "source_row",
    )

    if record.source_row < 2:
        raise ValueError("Source row must be at least 2.")

    expected_header = observation_date.strftime("MO%m%Y")

    if record.source_period_header != expected_header:
        raise ValueError("Source period header does not match observation date.")


def build_cpi_fact_record(
    observation: Mapping[str, Any],
    lookup: DimensionKeyLookup,
) -> CpiObservationFactRecord:
    """Convert a Silver CPI observation into a warehouse fact."""

    observation_date = observation.get("observation_date")

    if type(observation_date) is not date:
        raise ValueError("Invalid CPI observation date.")

    expected_date_key = create_date_key(observation_date)

    year = observation.get("year")
    month = observation.get("month")

    if (
        type(year) is not int
        or type(month) is not int
        or year != observation_date.year
        or month != observation_date.month
    ):
        raise ValueError("CPI observation date metadata is inconsistent.")

    series_id = validate_business_key(
        observation.get("series_id"),
        "series_id",
    )

    dataset_id = validate_business_key(
        observation.get("source_dataset_id"),
        "source_dataset_id",
    )

    checksum = validate_business_key(
        observation.get("source_sha256"),
        "source_sha256",
    )

    date_key = lookup.resolve_date_key(observation_date)

    if date_key != expected_date_key:
        raise ValueError("Resolved date key is inconsistent.")

    cpi_series_key = lookup.resolve_series_key(series_id)

    source_key = lookup.resolve_source_key(
        dataset_id,
        checksum,
    )

    record = CpiObservationFactRecord(
        date_key=date_key,
        cpi_series_key=cpi_series_key,
        source_key=source_key,
        raw_index_value=observation["raw_index_value"],
        index_value=observation["index_value"],
        mom_inflation_pct=observation["mom_inflation_pct"],
        yoy_inflation_pct=observation["yoy_inflation_pct"],
        is_missing=observation["is_missing"],
        source_description=observation["source_description"],
        source_detail=observation["source_detail"],
        source_start_period=observation["source_start_period"],
        source_workbook=observation["source_workbook"],
        source_worksheet=observation["source_worksheet"],
        source_row=observation["source_row"],
        source_period_header=observation["source_period_header"],
    )

    validate_cpi_fact_record(record)

    return record


def validate_cpi_fact_records(
    records: Iterable[CpiObservationFactRecord],
) -> None:
    """Validate fact records and enforce unique business keys."""

    business_keys: set[tuple[int, int]] = set()

    for record in records:
        validate_cpi_fact_record(record)

        if record.business_key in business_keys:
            raise ValueError(f"Duplicate CPI fact business key: {record.business_key}.")

        business_keys.add(record.business_key)

    if not business_keys:
        raise ValueError("CPI fact records must not be empty.")


def generate_cpi_fact_records(
    observations: Iterable[Mapping[str, Any]],
    lookup: DimensionKeyLookup,
) -> list[CpiObservationFactRecord]:
    """Generate validated and deterministically ordered facts."""

    records = [
        build_cpi_fact_record(observation, lookup) for observation in observations
    ]

    validate_cpi_fact_records(records)

    return sorted(
        records,
        key=lambda record: record.business_key,
    )


def reconcile_cpi_fact_records(
    observations: Iterable[Mapping[str, Any]],
    records: Iterable[CpiObservationFactRecord],
    lookup: DimensionKeyLookup,
) -> CpiFactReconciliationReport:
    """Reconcile generated facts against Silver observations."""

    silver_records = list(observations)
    fact_records = list(records)

    expected = generate_cpi_fact_records(
        silver_records,
        lookup,
    )

    validate_cpi_fact_records(fact_records)

    actual = sorted(
        fact_records,
        key=lambda record: record.business_key,
    )

    if actual != expected:
        raise ValueError("CPI fact records do not match Silver observations.")

    return CpiFactReconciliationReport(
        silver_records=len(silver_records),
        fact_records=len(fact_records),
        available_indices=sum(
            record.index_value is not None for record in fact_records
        ),
        missing_indices=sum(record.is_missing for record in fact_records),
        available_mom_rates=sum(
            record.mom_inflation_pct is not None for record in fact_records
        ),
        available_yoy_rates=sum(
            record.yoy_inflation_pct is not None for record in fact_records
        ),
        unique_business_keys=len({record.business_key for record in fact_records}),
    )


def enforce_cpi_fact_reconciliation(
    report: CpiFactReconciliationReport,
) -> None:
    """Prevent loading when fact reconciliation fails."""

    if not report.passed:
        raise ValueError("CPI fact reconciliation failed.")
