from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Any

from za_fuel_pipeline.database.calendar import create_date_key

MAX_INTEGER = 2_147_483_647
MAX_BIGINT = 9_223_372_036_854_775_807

SourceBusinessKey = tuple[str, str]


def validate_surrogate_key(
    value: Any,
    field_name: str,
    maximum: int = MAX_INTEGER,
) -> int:
    """Validate a positive database surrogate key."""

    if type(value) is not int:
        raise ValueError(f"{field_name} must be an integer.")

    if not 1 <= value <= maximum:
        raise ValueError(f"{field_name} is outside the supported range.")

    return value


def validate_business_key(
    value: Any,
    field_name: str,
) -> str:
    """Validate a nonempty dimension business key."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be nonempty text.")

    if value != value.strip() or "\x00" in value:
        raise ValueError(f"Invalid business key: {field_name}.")

    return value


def build_date_key_lookup(
    rows: Iterable[Mapping[str, Any]],
) -> dict[date, int]:
    """Build a calendar date to date key lookup."""

    lookup: dict[date, int] = {}
    used_keys: set[int] = set()

    for row in rows:
        calendar_date = row.get("calendar_date")

        if type(calendar_date) is not date:
            raise ValueError("Invalid dimension calendar date.")

        date_key = validate_surrogate_key(
            row.get("date_key"),
            "date_key",
        )

        expected_key = create_date_key(calendar_date)

        if date_key != expected_key:
            raise ValueError(f"Date key mismatch for {calendar_date}.")

        if calendar_date in lookup:
            raise ValueError(f"Duplicate calendar date: {calendar_date}.")

        if date_key in used_keys:
            raise ValueError(f"Duplicate date key: {date_key}.")

        lookup[calendar_date] = date_key
        used_keys.add(date_key)

    if not lookup:
        raise ValueError("Date dimension lookup must not be empty.")

    return lookup


def build_series_key_lookup(
    rows: Iterable[Mapping[str, Any]],
    key_column: str,
) -> dict[str, int]:
    """Build a series identifier to surrogate key lookup."""

    if key_column not in {
        "fuel_series_key",
        "cpi_series_key",
    }:
        raise ValueError(f"Unsupported series key column: {key_column}.")

    lookup: dict[str, int] = {}
    used_keys: set[int] = set()

    for row in rows:
        series_id = validate_business_key(
            row.get("series_id"),
            "series_id",
        )

        series_key = validate_surrogate_key(
            row.get(key_column),
            key_column,
        )

        if series_id in lookup:
            raise ValueError(f"Duplicate series ID: {series_id}.")

        if series_key in used_keys:
            raise ValueError(f"Duplicate series key: {series_key}.")

        lookup[series_id] = series_key
        used_keys.add(series_key)

    if not lookup:
        raise ValueError("Series dimension lookup must not be empty.")

    return lookup


def build_source_key_lookup(
    rows: Iterable[Mapping[str, Any]],
) -> dict[SourceBusinessKey, int]:
    """Build a versioned source identifier lookup."""

    lookup: dict[SourceBusinessKey, int] = {}
    used_keys: set[int] = set()

    for row in rows:
        dataset_id = validate_business_key(
            row.get("dataset_id"),
            "dataset_id",
        )

        checksum = validate_business_key(
            row.get("source_sha256"),
            "source_sha256",
        )

        if len(checksum) != 64 or any(
            character not in "0123456789abcdef" for character in checksum
        ):
            raise ValueError(f"Invalid source checksum: {checksum}.")

        source_key = validate_surrogate_key(
            row.get("source_key"),
            "source_key",
            MAX_BIGINT,
        )

        business_key = (dataset_id, checksum)

        if business_key in lookup:
            raise ValueError(f"Duplicate source business key: {business_key}.")

        if source_key in used_keys:
            raise ValueError(f"Duplicate source key: {source_key}.")

        lookup[business_key] = source_key
        used_keys.add(source_key)

    if not lookup:
        raise ValueError("Source dimension lookup must not be empty.")

    return lookup


@dataclass(frozen=True)
class DimensionKeyLookup:
    """Validated dimension keys required by fact records."""

    date_keys: Mapping[date, int]
    series_keys: Mapping[str, int]
    source_keys: Mapping[SourceBusinessKey, int]

    def resolve_date_key(
        self,
        observation_date: date,
    ) -> int:
        """Resolve an observation date."""

        if observation_date not in self.date_keys:
            raise ValueError(f"Unknown dimension date: {observation_date}.")

        return self.date_keys[observation_date]

    def resolve_series_key(
        self,
        series_id: str,
    ) -> int:
        """Resolve an analytical series identifier."""

        if series_id not in self.series_keys:
            raise ValueError(f"Unknown dimension series: {series_id}.")

        return self.series_keys[series_id]

    def resolve_source_key(
        self,
        dataset_id: str,
        checksum: str,
    ) -> int:
        """Resolve an exact version of a source dataset."""

        business_key = (dataset_id, checksum)

        if business_key not in self.source_keys:
            raise ValueError(f"Unknown source version: {business_key}.")

        return self.source_keys[business_key]


def build_dimension_key_lookup(
    date_rows: Iterable[Mapping[str, Any]],
    series_rows: Iterable[Mapping[str, Any]],
    source_rows: Iterable[Mapping[str, Any]],
    series_key_column: str,
) -> DimensionKeyLookup:
    """Construct validated, read-only dimension lookups."""

    return DimensionKeyLookup(
        date_keys=MappingProxyType(build_date_key_lookup(date_rows)),
        series_keys=MappingProxyType(
            build_series_key_lookup(
                series_rows,
                series_key_column,
            )
        ),
        source_keys=MappingProxyType(build_source_key_lookup(source_rows)),
    )
