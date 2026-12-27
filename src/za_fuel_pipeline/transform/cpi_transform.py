from datetime import date
from decimal import Decimal
from typing import Any

from za_fuel_pipeline.extract.cpi_excel import (
    parse_period_header,
    validate_headers,
)
from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
)

BRONZE_SCHEMA_VERSION = "1.0"


def require_text(
    data: dict[str, Any],
    field: str,
) -> str:
    """Return a required non-empty text field."""

    value = data.get(field)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid CPI Bronze field: {field}")

    return value


def optional_text(
    data: dict[str, Any],
    field: str,
) -> str | None:
    """Return nullable source metadata without changing its value."""

    if field not in data:
        raise ValueError(f"Missing CPI metadata field: {field}")

    value = data[field]

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(f"Invalid CPI metadata field: {field}")

    return value


def normalise_index_value(
    value: Any,
) -> Decimal | None:
    """Convert an extracted CPI index to Decimal."""

    if value is None or value == "":
        return None

    if type(value) not in (int, float, Decimal):
        raise ValueError(f"Invalid CPI index value: {value!r}")

    number = Decimal(str(value))

    if not number.is_finite() or number <= 0:
        raise ValueError(f"CPI index must be finite and positive: {value!r}")

    return number


def get_period_dates(
    data: dict[str, Any],
) -> list[date]:
    """Validate monthly headers and return observation dates."""

    metadata_headers = data.get("metadata_headers")
    period_headers = data.get("period_headers")

    if not isinstance(metadata_headers, list):
        raise ValueError("CPI metadata headers must be a list.")

    if not isinstance(period_headers, list):
        raise ValueError("CPI period headers must be a list.")

    validated_headers = validate_headers(tuple(metadata_headers + period_headers))

    dates = [parse_period_header(header) for header in validated_headers]

    if type(data.get("total_periods")) is not int or data["total_periods"] != len(
        dates
    ):
        raise ValueError("CPI period count does not match period headers.")

    if data.get("first_period") != dates[0].isoformat():
        raise ValueError("CPI first period does not match period headers.")

    if data.get("last_period") != dates[-1].isoformat():
        raise ValueError("CPI last period does not match period headers.")

    return dates


def select_source_series(
    rows: list[dict[str, Any]],
    definition: CpiSeries,
    registry: CpiSeriesRegistry,
) -> dict[str, Any]:
    """Select exactly one source row using registry metadata."""

    expected_metadata = {
        "H01": registry.publication_code,
        "H03": definition.source_series_id,
        "H04": definition.source_category,
        "H13": registry.geography,
        "H17": registry.measurement_type,
        "H18": registry.index_base_period,
        "H25": registry.frequency,
    }

    matches: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each CPI source series must be an object.")

        metadata = row.get("metadata")

        if not isinstance(metadata, dict):
            raise ValueError("CPI source series metadata must be an object.")

        if all(
            metadata.get(field) == expected
            for field, expected in expected_metadata.items()
        ):
            matches.append(row)

    if not matches:
        raise ValueError(f"No matching CPI source series: {definition.series_id}")

    if len(matches) > 1:
        raise ValueError(
            f"Ambiguous CPI source series: "
            f"{definition.series_id}; "
            f"found {len(matches)} matches"
        )

    return matches[0]


def validate_bronze_metadata(
    data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    """Validate required CPI Bronze dataset metadata."""

    if data.get("schema_version") != BRONZE_SCHEMA_VERSION:
        raise ValueError("Unsupported CPI Bronze schema version.")

    if data.get("source") != registry.provider:
        raise ValueError("CPI Bronze provider does not match registry.")

    if data.get("source_group") != registry.dataset:
        raise ValueError("CPI Bronze source group does not match registry.")

    required_fields = (
        "dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
        "workbook_name",
        "worksheet_name",
    )

    for field in required_fields:
        require_text(data, field)


def transform_cpi_series(
    data: dict[str, Any],
    row: dict[str, Any],
    definition: CpiSeries,
    period_dates: list[date],
) -> list[CpiObservation]:
    """Transform one selected CPI series into monthly records."""

    metadata = row.get("metadata")

    if not isinstance(metadata, dict):
        raise ValueError("CPI source series metadata must be an object.")

    source_row = row.get("source_row")

    if type(source_row) is not int or source_row < 2:
        raise ValueError(f"Invalid CPI source row: {source_row!r}")

    observations = row.get("observations")

    if not isinstance(observations, list):
        raise ValueError(f"CPI observations must be a list: {definition.series_id}")

    if len(observations) != len(period_dates):
        raise ValueError(f"CPI observation count mismatch: {definition.series_id}")

    source_description = optional_text(metadata, "H05")
    source_detail = optional_text(metadata, "H06")
    source_start_period = require_text(metadata, "H24")

    records: list[CpiObservation] = []

    for period_date, period_header, raw_value in zip(
        period_dates,
        data["period_headers"],
        observations,
        strict=True,
    ):
        try:
            index_value = normalise_index_value(raw_value)

        except ValueError as exc:
            raise ValueError(
                f"Invalid observation for "
                f"{definition.series_id} at "
                f"{period_header}: {exc}"
            ) from exc

        record = CpiObservation(
            observation_date=period_date,
            year=period_date.year,
            month=period_date.month,
            series_id=definition.series_id,
            series_name=definition.name,
            series_group=definition.group,
            source_series_id=definition.source_series_id,
            source_category=require_text(metadata, "H04"),
            source_description=source_description,
            source_detail=source_detail,
            geography=require_text(metadata, "H13"),
            measurement_type=require_text(metadata, "H17"),
            index_base_period=require_text(metadata, "H18"),
            frequency=require_text(metadata, "H25"),
            source_start_period=source_start_period,
            raw_index_value=(None if index_value is None else str(raw_value)),
            index_value=index_value,
            mom_inflation_pct=None,
            yoy_inflation_pct=None,
            is_missing=index_value is None,
            source_dataset_id=require_text(data, "dataset_id"),
            source_file=require_text(data, "source_file"),
            source_url=require_text(data, "source_url"),
            source_sha256=require_text(data, "source_sha256"),
            source_workbook=require_text(data, "workbook_name"),
            source_worksheet=require_text(data, "worksheet_name"),
            source_row=source_row,
            source_period_header=period_header,
        )

        records.append(record)

    return records


def transform_cpi_observations(
    data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> list[CpiObservation]:
    """Transform all registered CPI series into Silver records."""

    validate_bronze_metadata(data, registry)

    period_dates = get_period_dates(data)

    rows = data.get("series")

    if not isinstance(rows, list) or not rows:
        raise ValueError("CPI Bronze series must be a non-empty list.")

    if type(data.get("total_series")) is not int or data["total_series"] != len(rows):
        raise ValueError("CPI Bronze series count does not match source rows.")

    records: list[CpiObservation] = []

    for definition in registry.series:
        row = select_source_series(
            rows,
            definition,
            registry,
        )

        records.extend(
            transform_cpi_series(
                data,
                row,
                definition,
                period_dates,
            )
        )

    expected_count = len(registry.series) * len(period_dates)

    if len(records) != expected_count:
        raise ValueError(
            f"CPI transformation record count mismatch: "
            f"expected {expected_count}, "
            f"received {len(records)}"
        )

    keys = {record.primary_key for record in records}

    if len(keys) != len(records):
        raise ValueError("Duplicate CPI observation primary keys detected.")

    return sorted(
        records,
        key=lambda record: record.primary_key,
    )
