import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = Path("config/cpi_series.json")

SCHEMA_VERSION = "1.0"

SERIES_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")

SOURCE_ID_PATTERN = re.compile(r"[A-Z0-9]+")

ALLOWED_GROUPS = frozenset(
    {
        "headline",
        "food_and_beverages",
        "food",
        "beverages",
        "transport",
    }
)

EXPECTED_METADATA = {
    "dataset": "inflation",
    "provider": "Statistics South Africa",
    "publication_code": "P0141",
    "country": "South Africa",
    "geography": "All urban areas",
    "measurement_type": "Index",
    "index_base_period": "Dec 2024 = 100",
    "frequency": "monthly",
}


@dataclass(frozen=True)
class CpiSeries:
    """Definition of an analytical CPI series."""

    series_id: str
    source_series_id: str
    source_category: str
    name: str
    group: str


@dataclass(frozen=True)
class CpiSeriesRegistry:
    """Validated CPI configuration and series definitions."""

    schema_version: str
    dataset: str
    provider: str
    publication_code: str
    country: str
    geography: str
    measurement_type: str
    index_base_period: str
    frequency: str
    series: tuple[CpiSeries, ...]


def require_string(
    data: dict[str, Any],
    field: str,
) -> str:
    """Return a required non-empty string."""

    value = data.get(field)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid CPI configuration field: {field}")

    if value != value.strip():
        raise ValueError(f"Unexpected whitespace in CPI field: {field}")

    return value


def parse_series(
    data: dict[str, Any],
) -> CpiSeries:
    """Validate and construct a CPI series definition."""

    series_id = require_string(data, "series_id")

    source_series_id = require_string(
        data,
        "source_series_id",
    )

    source_category = require_string(
        data,
        "source_category",
    )

    name = require_string(data, "name")

    group = require_string(data, "group")

    if SERIES_ID_PATTERN.fullmatch(series_id) is None:
        raise ValueError(f"Invalid internal CPI series ID: {series_id}")

    if SOURCE_ID_PATTERN.fullmatch(source_series_id) is None:
        raise ValueError(f"Invalid source CPI series ID: {source_series_id}")

    if group not in ALLOWED_GROUPS:
        raise ValueError(f"Unsupported CPI series group: {group}")

    return CpiSeries(
        series_id=series_id,
        source_series_id=source_series_id,
        source_category=source_category,
        name=name,
        group=group,
    )


def load_cpi_series_registry(
    config_path: Path = DEFAULT_CONFIG,
) -> CpiSeriesRegistry:
    """Load and validate the analytical CPI registry."""

    with config_path.open(
        "r",
        encoding="utf-8",
    ) as file:
        config = json.load(file)

    if not isinstance(config, dict):
        raise ValueError("CPI series configuration must be a JSON object.")

    schema_version = require_string(
        config,
        "schema_version",
    )

    if schema_version != SCHEMA_VERSION:
        raise ValueError(f"Unsupported CPI schema version: {schema_version}")

    for field, expected in EXPECTED_METADATA.items():
        actual = require_string(config, field)

        if actual != expected:
            raise ValueError(
                f"Invalid CPI configuration metadata: "
                f"{field} expected {expected!r}, "
                f"received {actual!r}"
            )

    entries = config.get("series")

    if not isinstance(entries, list) or not entries:
        raise ValueError("CPI series must be a non-empty list.")

    definitions: list[CpiSeries] = []

    internal_ids: set[str] = set()

    source_selectors: set[tuple[str, str]] = set()

    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each CPI series definition must be an object.")

        definition = parse_series(entry)

        if definition.series_id in internal_ids:
            raise ValueError(
                f"Duplicate internal CPI series ID: {definition.series_id}"
            )

        selector = (
            definition.source_series_id,
            definition.source_category,
        )

        if selector in source_selectors:
            raise ValueError(f"Duplicate CPI source selector: {selector}")

        internal_ids.add(definition.series_id)
        source_selectors.add(selector)

        definitions.append(definition)

    return CpiSeriesRegistry(
        schema_version=schema_version,
        dataset=EXPECTED_METADATA["dataset"],
        provider=EXPECTED_METADATA["provider"],
        publication_code=EXPECTED_METADATA["publication_code"],
        country=EXPECTED_METADATA["country"],
        geography=EXPECTED_METADATA["geography"],
        measurement_type=EXPECTED_METADATA["measurement_type"],
        index_base_period=EXPECTED_METADATA["index_base_period"],
        frequency=EXPECTED_METADATA["frequency"],
        series=tuple(definitions),
    )


def get_cpi_series(
    registry: CpiSeriesRegistry,
    series_id: str,
) -> CpiSeries:
    """Retrieve a series using its internal identifier."""

    for definition in registry.series:
        if definition.series_id == series_id:
            return definition

    raise ValueError(f"Unknown CPI series ID: {series_id}")
