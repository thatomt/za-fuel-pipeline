import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
    get_cpi_series,
    load_cpi_series_registry,
    parse_series,
)


@pytest.fixture
def series_definition() -> dict[str, Any]:
    """Create a valid analytical CPI series definition."""

    return {
        "series_id": "headline_cpi",
        "source_series_id": "CPS00000",
        "source_category": "CPI Headline",
        "name": "Headline CPI",
        "group": "headline",
    }


@pytest.fixture
def configuration(
    series_definition: dict[str, Any],
) -> dict[str, Any]:
    """Create a valid CPI registry configuration."""

    return {
        "schema_version": "1.0",
        "dataset": "inflation",
        "provider": "Statistics South Africa",
        "publication_code": "P0141",
        "country": "South Africa",
        "geography": "All urban areas",
        "measurement_type": "Index",
        "index_base_period": "Dec 2024 = 100",
        "frequency": "monthly",
        "series": [
            series_definition,
            {
                "series_id": "fuel",
                "source_series_id": "CPS07221",
                "source_category": "Fuel",
                "name": "Fuel",
                "group": "transport",
            },
        ],
    }


def write_config(
    path: Path,
    configuration: Any,
) -> Path:
    """Write a temporary CPI configuration."""

    path.write_text(
        json.dumps(configuration),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def config_path(
    tmp_path: Path,
    configuration: dict[str, Any],
) -> Path:
    """Create a temporary configuration file."""

    return write_config(
        tmp_path / "cpi_series.json",
        configuration,
    )


@pytest.fixture
def registry(
    config_path: Path,
) -> CpiSeriesRegistry:
    """Load a valid CPI series registry."""

    return load_cpi_series_registry(config_path)


# Valid configuration and registry


def test_load_valid_registry(
    registry: CpiSeriesRegistry,
) -> None:
    assert isinstance(registry, CpiSeriesRegistry)
    assert registry.schema_version == "1.0"
    assert registry.dataset == "inflation"
    assert len(registry.series) == 2


def test_registry_metadata(
    registry: CpiSeriesRegistry,
) -> None:
    assert registry.provider == "Statistics South Africa"
    assert registry.publication_code == "P0141"
    assert registry.country == "South Africa"
    assert registry.geography == "All urban areas"
    assert registry.measurement_type == "Index"
    assert registry.index_base_period == "Dec 2024 = 100"
    assert registry.frequency == "monthly"


def test_parse_valid_series(
    series_definition: dict[str, Any],
) -> None:
    result = parse_series(series_definition)

    assert isinstance(result, CpiSeries)
    assert result.series_id == "headline_cpi"
    assert result.source_series_id == "CPS00000"
    assert result.source_category == "CPI Headline"
    assert result.name == "Headline CPI"
    assert result.group == "headline"


def test_registry_preserves_series_order(
    registry: CpiSeriesRegistry,
) -> None:
    assert isinstance(registry.series, tuple)

    assert [definition.series_id for definition in registry.series] == [
        "headline_cpi",
        "fuel",
    ]


def test_registry_is_immutable(
    registry: CpiSeriesRegistry,
) -> None:
    with pytest.raises(FrozenInstanceError):
        registry.dataset = "incorrect"  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        registry.series[0].name = "incorrect"  # type: ignore[misc]


# Configuration loading failures


def test_missing_configuration(
    tmp_path: Path,
) -> None:
    with pytest.raises(FileNotFoundError):
        load_cpi_series_registry(tmp_path / "missing.json")


def test_invalid_configuration_json(
    tmp_path: Path,
) -> None:
    path = tmp_path / "invalid.json"

    path.write_text(
        "Invalid JSON",
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        load_cpi_series_registry(path)


@pytest.mark.parametrize(
    "invalid_configuration",
    [
        [],
        None,
    ],
)
def test_configuration_not_object(
    tmp_path: Path,
    invalid_configuration: Any,
) -> None:
    path = write_config(
        tmp_path / "invalid.json",
        invalid_configuration,
    )

    with pytest.raises(
        ValueError,
        match="must be a JSON object",
    ):
        load_cpi_series_registry(path)


# Schema version validation


def test_unsupported_schema_version(
    config_path: Path,
    configuration: dict[str, Any],
) -> None:
    configuration["schema_version"] = "2.0"

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="Unsupported CPI schema version",
    ):
        load_cpi_series_registry(config_path)


def test_missing_schema_version(
    config_path: Path,
    configuration: dict[str, Any],
) -> None:
    del configuration["schema_version"]

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="Invalid CPI configuration field: schema_version",
    ):
        load_cpi_series_registry(config_path)


# Configuration metadata validation


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("dataset", "fuel_prices"),
        ("provider", "Incorrect provider"),
        ("publication_code", "P0000"),
        ("country", "Nigeria"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2025 = 100"),
        ("frequency", "annual"),
    ],
)
def test_invalid_configuration_metadata(
    config_path: Path,
    configuration: dict[str, Any],
    field: str,
    invalid_value: str,
) -> None:
    configuration[field] = invalid_value

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match=f"Invalid CPI configuration metadata: {field}",
    ):
        load_cpi_series_registry(config_path)


# Series collection validation


@pytest.mark.parametrize(
    "invalid_series",
    [
        [],
        None,
        {},
    ],
)
def test_invalid_series_collection(
    config_path: Path,
    configuration: dict[str, Any],
    invalid_series: Any,
) -> None:
    configuration["series"] = invalid_series

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="CPI series must be a non-empty list",
    ):
        load_cpi_series_registry(config_path)


def test_series_definition_not_object(
    config_path: Path,
    configuration: dict[str, Any],
) -> None:
    configuration["series"] = ["headline_cpi"]

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="Each CPI series definition must be an object",
    ):
        load_cpi_series_registry(config_path)


# Required series fields


@pytest.mark.parametrize(
    "field",
    [
        "series_id",
        "source_series_id",
        "source_category",
        "name",
        "group",
    ],
)
def test_missing_series_field(
    series_definition: dict[str, Any],
    field: str,
) -> None:
    del series_definition[field]

    with pytest.raises(
        ValueError,
        match=f"Invalid CPI configuration field: {field}",
    ):
        parse_series(series_definition)


# Invalid field values


@pytest.mark.parametrize(
    "invalid_value",
    [
        "",
        "   ",
        None,
    ],
)
def test_invalid_required_string(
    series_definition: dict[str, Any],
    invalid_value: Any,
) -> None:
    series_definition["name"] = invalid_value

    with pytest.raises(
        ValueError,
        match="Invalid CPI configuration field: name",
    ):
        parse_series(series_definition)


def test_unexpected_field_whitespace(
    series_definition: dict[str, Any],
) -> None:
    series_definition["name"] = " Headline CPI "

    with pytest.raises(
        ValueError,
        match="Unexpected whitespace in CPI field: name",
    ):
        parse_series(series_definition)


# Identifier validation


@pytest.mark.parametrize(
    "invalid_id",
    [
        "Headline_CPI",
        "1headline",
        "headline-cpi",
    ],
)
def test_invalid_internal_series_id(
    series_definition: dict[str, Any],
    invalid_id: str,
) -> None:
    series_definition["series_id"] = invalid_id

    with pytest.raises(
        ValueError,
        match="Invalid internal CPI series ID",
    ):
        parse_series(series_definition)


@pytest.mark.parametrize(
    "invalid_id",
    [
        "cps00000",
        "CPS-00000",
        "CPS 00000",
    ],
)
def test_invalid_source_series_id(
    series_definition: dict[str, Any],
    invalid_id: str,
) -> None:
    series_definition["source_series_id"] = invalid_id

    with pytest.raises(
        ValueError,
        match="Invalid source CPI series ID",
    ):
        parse_series(series_definition)


# Analytical group validation


def test_unsupported_analytical_group(
    series_definition: dict[str, Any],
) -> None:
    series_definition["group"] = "unknown"

    with pytest.raises(
        ValueError,
        match="Unsupported CPI series group",
    ):
        parse_series(series_definition)


# Duplicate detection


def test_duplicate_internal_series_id(
    config_path: Path,
    configuration: dict[str, Any],
) -> None:
    configuration["series"][1]["series_id"] = "headline_cpi"

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="Duplicate internal CPI series ID",
    ):
        load_cpi_series_registry(config_path)


def test_duplicate_source_selector(
    config_path: Path,
    configuration: dict[str, Any],
) -> None:
    configuration["series"][1]["source_series_id"] = "CPS00000"

    configuration["series"][1]["source_category"] = "CPI Headline"

    write_config(config_path, configuration)

    with pytest.raises(
        ValueError,
        match="Duplicate CPI source selector",
    ):
        load_cpi_series_registry(config_path)


# Series retrieval


def test_get_registered_series(
    registry: CpiSeriesRegistry,
) -> None:
    headline = get_cpi_series(
        registry,
        "headline_cpi",
    )

    fuel = get_cpi_series(
        registry,
        "fuel",
    )

    assert headline.source_series_id == "CPS00000"
    assert fuel.source_series_id == "CPS07221"
    assert fuel.group == "transport"


def test_get_unknown_series(
    registry: CpiSeriesRegistry,
) -> None:
    with pytest.raises(
        ValueError,
        match="Unknown CPI series ID",
    ):
        get_cpi_series(
            registry,
            "unknown_series",
        )
