from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from za_fuel_pipeline.database.calendar import create_date_key
from za_fuel_pipeline.database.dimension_keys import (
    MAX_BIGINT,
    MAX_INTEGER,
    DimensionKeyLookup,
    validate_business_key,
    validate_surrogate_key,
)
from za_fuel_pipeline.transform.normalise import (
    normalise_price,
    normalise_region,
)

MAX_SMALLINT = 32_767

CENTS_PRECISION = 12
CENTS_SCALE = 3

ZAR_PRECISION = 12
ZAR_SCALE = 5


@dataclass(frozen=True)
class FuelPriceFactRecord:
    """Database-ready monthly fuel price observation."""

    date_key: int
    fuel_series_key: int
    source_key: int
    raw_price: str | None
    price_cents_per_litre: Decimal | None
    price_zar_per_litre: Decimal | None
    is_missing: bool
    source_region: str
    source_product: str
    source_page: int
    source_table: int
    source_rows: tuple[int, ...]
    source_column: int

    @property
    def business_key(self) -> tuple[int, int]:
        """Return the monthly fuel price business key."""

        return (
            self.date_key,
            self.fuel_series_key,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return values suitable for database insertion."""

        values = asdict(self)

        values["source_rows"] = list(self.source_rows)

        return values


@dataclass(frozen=True)
class FuelFactReconciliationReport:
    """Summary of Silver to fuel fact record reconciliation."""

    silver_records: int
    fact_records: int
    available_prices: int
    missing_prices: int
    unique_business_keys: int

    @property
    def passed(self) -> bool:
        """Return whether all record counts reconcile."""

        return (
            self.silver_records > 0
            and self.silver_records == self.fact_records
            and self.fact_records == self.unique_business_keys
            and self.available_prices >= 0
            and self.missing_prices >= 0
            and self.available_prices + self.missing_prices == self.fact_records
        )


def validate_decimal_value(
    value: Any,
    field_name: str,
    precision: int,
    scale: int,
) -> Decimal:
    """Validate a positive, exactly representable numeric value."""

    if not isinstance(value, Decimal):
        raise ValueError(f"{field_name} must be a Decimal.")

    if not value.is_finite() or value <= 0:
        raise ValueError(f"{field_name} must be finite and positive.")

    maximum = Decimal(10) ** (precision - scale)

    if value >= maximum:
        raise ValueError(f"{field_name} exceeds database precision.")

    quantum = Decimal(1).scaleb(-scale)

    with localcontext() as context:
        context.prec = max(precision + 5, 28)

        if value != value.quantize(quantum):
            raise ValueError(f"{field_name} exceeds database scale.")

    return value


def validate_source_text(
    value: Any,
    field_name: str,
    maximum_length: int,
) -> str:
    """Validate source text without silently truncating it."""

    text = validate_business_key(
        value,
        field_name,
    )

    if len(text) > maximum_length:
        raise ValueError(f"{field_name} exceeds database length.")

    return text


def validate_source_rows(
    values: Any,
) -> tuple[int, ...]:
    """Validate zero-based source row coordinates."""

    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError("Source rows must be a nonempty sequence.")

    rows: list[int] = []

    for value in values:
        if type(value) is not int:
            raise ValueError("Source row must be an integer.")

        if not 0 <= value <= MAX_INTEGER:
            raise ValueError("Source row is outside the supported range.")

        rows.append(value)

    if rows != sorted(set(rows)):
        raise ValueError("Source rows must be unique and ordered.")

    return tuple(rows)


def validate_fact_date_key(
    date_key: int,
) -> None:
    """Validate the warehouse YYYYMM date key."""

    validate_surrogate_key(
        date_key,
        "date_key",
    )

    year, month = divmod(date_key, 100)

    if not 1900 <= year <= 2100:
        raise ValueError("Fact date key has an invalid year.")

    if not 1 <= month <= 12:
        raise ValueError("Fact date key has an invalid month.")


def validate_fuel_fact_record(
    record: FuelPriceFactRecord,
) -> None:
    """Validate a database-ready fuel fact record."""

    validate_fact_date_key(record.date_key)

    validate_surrogate_key(
        record.fuel_series_key,
        "fuel_series_key",
    )

    validate_surrogate_key(
        record.source_key,
        "source_key",
        MAX_BIGINT,
    )

    if type(record.is_missing) is not bool:
        raise ValueError("is_missing must be a boolean.")

    if record.is_missing:
        if any(
            value is not None
            for value in (
                record.raw_price,
                record.price_cents_per_litre,
                record.price_zar_per_litre,
            )
        ):
            raise ValueError("Missing observation contains price values.")

    else:
        if (
            not isinstance(record.raw_price, str)
            or not record.raw_price.strip()
            or "\x00" in record.raw_price
        ):
            raise ValueError("Available observation requires a valid raw price.")

        cents = validate_decimal_value(
            record.price_cents_per_litre,
            "price_cents_per_litre",
            CENTS_PRECISION,
            CENTS_SCALE,
        )

        zar = validate_decimal_value(
            record.price_zar_per_litre,
            "price_zar_per_litre",
            ZAR_PRECISION,
            ZAR_SCALE,
        )

        with localcontext() as context:
            context.prec = 28

            if cents != zar * Decimal(100):
                raise ValueError("Inconsistent cents-to-rand conversion.")

        if normalise_price(record.raw_price) != cents:
            raise ValueError("Raw price does not match normalized price.")

    validate_source_text(
        record.source_region,
        "source_region",
        50,
    )

    normalise_region(record.source_region)

    validate_source_text(
        record.source_product,
        "source_product",
        200,
    )

    validate_surrogate_key(
        record.source_page,
        "source_page",
    )

    validate_surrogate_key(
        record.source_table,
        "source_table",
    )

    validate_source_rows(record.source_rows)

    validate_surrogate_key(
        record.source_column,
        "source_column",
        MAX_SMALLINT,
    )


def build_fuel_fact_record(
    observation: Mapping[str, Any],
    lookup: DimensionKeyLookup,
) -> FuelPriceFactRecord:
    """Convert a Silver observation into a fuel fact record."""

    observation_date = observation.get("price_date")

    if type(observation_date) is not date:
        raise ValueError("Invalid fuel observation date.")

    expected_date_key = create_date_key(observation_date)

    if (
        type(observation.get("year")) is not int
        or observation["year"] != observation_date.year
        or type(observation.get("month")) is not int
        or observation["month"] != observation_date.month
    ):
        raise ValueError("Fuel observation date metadata is inconsistent.")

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

    record = FuelPriceFactRecord(
        date_key=date_key,
        fuel_series_key=lookup.resolve_series_key(series_id),
        source_key=lookup.resolve_source_key(
            dataset_id,
            checksum,
        ),
        raw_price=observation["raw_price"],
        price_cents_per_litre=observation["price_cents_per_litre"],
        price_zar_per_litre=observation["price_zar_per_litre"],
        is_missing=observation["is_missing"],
        source_region=observation["source_region"],
        source_product=observation["source_product"],
        source_page=observation["source_page"],
        source_table=observation["source_table"],
        source_rows=validate_source_rows(observation["source_rows"]),
        source_column=observation["source_column"],
    )

    validate_fuel_fact_record(record)

    if normalise_region(record.source_region) != observation.get("region"):
        raise ValueError("Source region does not match standardized region.")

    return record


def validate_fuel_fact_records(
    records: Iterable[FuelPriceFactRecord],
) -> None:
    """Validate fuel fact records and enforce unique grain."""

    business_keys: set[tuple[int, int]] = set()

    for record in records:
        validate_fuel_fact_record(record)

        if record.business_key in business_keys:
            raise ValueError(
                f"Duplicate fuel fact business key: {record.business_key}."
            )

        business_keys.add(record.business_key)

    if not business_keys:
        raise ValueError("Fuel fact records must not be empty.")


def generate_fuel_fact_records(
    observations: Iterable[Mapping[str, Any]],
    lookup: DimensionKeyLookup,
) -> list[FuelPriceFactRecord]:
    """Generate validated and deterministically ordered facts."""

    records = [
        build_fuel_fact_record(observation, lookup) for observation in observations
    ]

    validate_fuel_fact_records(records)

    return sorted(
        records,
        key=lambda record: record.business_key,
    )


def reconcile_fuel_fact_records(
    observations: Iterable[Mapping[str, Any]],
    records: Iterable[FuelPriceFactRecord],
    lookup: DimensionKeyLookup,
) -> FuelFactReconciliationReport:
    """Reconcile fact records against their Silver observations."""

    silver_records = list(observations)
    fact_records = list(records)

    expected = generate_fuel_fact_records(
        silver_records,
        lookup,
    )

    validate_fuel_fact_records(fact_records)

    actual = sorted(
        fact_records,
        key=lambda record: record.business_key,
    )

    if expected != actual:
        raise ValueError("Fuel fact records do not match Silver observations.")

    return FuelFactReconciliationReport(
        silver_records=len(silver_records),
        fact_records=len(actual),
        available_prices=sum(not record.is_missing for record in actual),
        missing_prices=sum(record.is_missing for record in actual),
        unique_business_keys=len({record.business_key for record in actual}),
    )


def enforce_fuel_fact_reconciliation(
    report: FuelFactReconciliationReport,
) -> None:
    """Reject unsuccessful fact reconciliation."""

    if not report.passed:
        raise ValueError("Fuel fact reconciliation failed.")
