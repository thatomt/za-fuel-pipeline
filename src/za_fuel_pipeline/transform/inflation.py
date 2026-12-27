from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from za_fuel_pipeline.transform.cpi_records import CpiObservation

DEFAULT_DECIMAL_PLACES = 4
MAX_DECIMAL_PLACES = 10


def validate_decimal_places(decimal_places: int) -> None:
    """Validate the requested inflation rounding precision."""

    if type(decimal_places) is not int or not 0 <= decimal_places <= MAX_DECIMAL_PLACES:
        raise ValueError(
            f"Decimal places must be an integer between 0 and {MAX_DECIMAL_PLACES}."
        )


def shift_months(
    period: date,
    months: int,
) -> date:
    """Shift a monthly observation date by calendar months."""

    if period.day != 1:
        raise ValueError("Observation date must be the first day of a month.")

    if type(months) is not int:
        raise ValueError("Month offset must be an integer.")

    month_index = period.year * 12 + period.month - 1 + months

    year, month = divmod(month_index, 12)

    return date(year, month + 1, 1)


def validate_index_value(value: Decimal) -> None:
    """Ensure that a CPI index is finite and positive."""

    if not isinstance(value, Decimal):
        raise ValueError("CPI index must be a Decimal.")

    if not value.is_finite() or value <= 0:
        raise ValueError("CPI index must be finite and positive.")


def calculate_inflation_rate(
    current_index: Decimal,
    previous_index: Decimal,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> Decimal:
    """Calculate percentage change between two CPI indices."""

    validate_decimal_places(decimal_places)

    validate_index_value(current_index)
    validate_index_value(previous_index)

    rounding_unit = Decimal("1").scaleb(-decimal_places)

    with localcontext() as context:
        context.prec = 50
        context.rounding = ROUND_HALF_UP

        rate = (current_index / previous_index - Decimal("1")) * Decimal("100")

        result = rate.quantize(
            rounding_unit,
            rounding=ROUND_HALF_UP,
        )

    if result == 0:
        return result.copy_abs()

    return result


def validate_observation(
    record: CpiObservation,
) -> None:
    """Validate fields required for inflation calculations."""

    if record.observation_date.day != 1:
        raise ValueError(f"Invalid observation date: {record.primary_key}")

    if (
        record.year != record.observation_date.year
        or record.month != record.observation_date.month
    ):
        raise ValueError(f"Inconsistent observation period: {record.primary_key}")

    if record.is_missing != (record.index_value is None):
        raise ValueError(f"Inconsistent missing index flag: {record.primary_key}")

    if record.index_value is not None:
        validate_index_value(record.index_value)


def validate_comparison(
    current: CpiObservation,
    previous: CpiObservation,
) -> None:
    """Ensure that historical CPI observations are comparable."""

    comparison_fields = (
        "series_id",
        "source_series_id",
        "source_category",
        "geography",
        "measurement_type",
        "index_base_period",
        "frequency",
    )

    for field in comparison_fields:
        if getattr(current, field) != getattr(previous, field):
            raise ValueError(
                f"Incompatible CPI comparison for {current.primary_key}: {field}"
            )


def build_observation_lookup(
    records: list[CpiObservation],
) -> dict[tuple[date, str], CpiObservation]:
    """Build a validated lookup indexed by observation primary key."""

    lookup: dict[
        tuple[date, str],
        CpiObservation,
    ] = {}

    for record in records:
        validate_observation(record)

        key = record.primary_key

        if key in lookup:
            raise ValueError(f"Duplicate CPI observation primary key: {key}")

        lookup[key] = record

    return lookup


def calculate_period_inflation(
    current: CpiObservation,
    previous: CpiObservation | None,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> Decimal | None:
    """Calculate inflation when both comparable indices exist."""

    validate_decimal_places(decimal_places)

    if previous is None:
        return None

    validate_comparison(current, previous)

    if (
        current.is_missing
        or previous.is_missing
        or current.index_value is None
        or previous.index_value is None
    ):
        return None

    return calculate_inflation_rate(
        current.index_value,
        previous.index_value,
        decimal_places,
    )


def calculate_inflation(
    records: list[CpiObservation],
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> list[CpiObservation]:
    """Calculate MoM and YoY inflation for all CPI observations."""

    validate_decimal_places(decimal_places)

    lookup = build_observation_lookup(records)

    results: list[CpiObservation] = []

    for record in sorted(
        records,
        key=lambda item: item.primary_key,
    ):
        previous_month = shift_months(
            record.observation_date,
            -1,
        )

        previous_year = shift_months(
            record.observation_date,
            -12,
        )

        monthly_record = lookup.get((previous_month, record.series_id))

        annual_record = lookup.get((previous_year, record.series_id))

        mom_rate = calculate_period_inflation(
            record,
            monthly_record,
            decimal_places,
        )

        yoy_rate = calculate_period_inflation(
            record,
            annual_record,
            decimal_places,
        )

        updated = replace(
            record,
            mom_inflation_pct=mom_rate,
            yoy_inflation_pct=yoy_rate,
        )

        results.append(updated)

    return results
