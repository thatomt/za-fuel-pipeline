"""Unit tests for the source registry."""

import json
from pathlib import Path
from typing import Any

import pytest

from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
    load_sources,
)


@pytest.fixture
def valid_dataset() -> dict[str, Any]:
    """Provide a valid dataset configuration."""

    return {
        "id": "fuel_price_history_2022",
        "year": 2022,
        "url": "https://example.com/fuel_prices.pdf",
        "filename": "fuel_price_history_2022.pdf",
        "format": "pdf",
    }


def write_config(
    tmp_path: Path,
    datasets: list[dict[str, Any]],
) -> Path:
    """Create a temporary source registry."""

    config_path = tmp_path / "sources.json"

    config = {
        "fuel_prices": {
            "provider": "DMPR",
            "datasets": datasets,
        }
    }

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    return config_path


def test_load_valid_sources(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
) -> None:
    """Load a valid dataset configuration."""

    config_path = write_config(tmp_path, [valid_dataset])

    sources = load_sources(config_path)

    assert len(sources) == 1
    assert isinstance(sources[0], DatasetSource)
    assert sources[0].id == valid_dataset["id"]
    assert sources[0].year == 2022
    assert sources[0].url == valid_dataset["url"]
    assert sources[0].filename == valid_dataset["filename"]
    assert sources[0].format == "pdf"


def test_missing_config(tmp_path: Path) -> None:
    """Reject a missing configuration file."""

    with pytest.raises(FileNotFoundError):
        load_sources(tmp_path / "missing.json")


def test_invalid_json(tmp_path: Path) -> None:
    """Reject malformed JSON."""

    config_path = tmp_path / "sources.json"
    config_path.write_text("{invalid json", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        load_sources(config_path)


def test_unknown_source_group(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
) -> None:
    """Reject an unregistered source group."""

    config_path = write_config(tmp_path, [valid_dataset])

    with pytest.raises(ValueError, match="Unknown source group"):
        load_sources(config_path, "unknown")


def test_empty_datasets(tmp_path: Path) -> None:
    """Reject a source group without datasets."""

    config_path = write_config(tmp_path, [])

    with pytest.raises(ValueError, match="No datasets registered"):
        load_sources(config_path)


def test_missing_required_field(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
) -> None:
    """Reject incomplete dataset configurations."""

    del valid_dataset["url"]

    config_path = write_config(tmp_path, [valid_dataset])

    with pytest.raises(ValueError, match="Missing dataset fields"):
        load_sources(config_path)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("id", "", "Invalid dataset field"),
        ("year", "2022", "year must be an integer"),
        ("year", True, "year must be an integer"),
        ("year", 1800, "Invalid dataset year"),
        ("url", "http://example.com/file.pdf", "Invalid source URL"),
        ("url", "not-a-url", "Invalid source URL"),
        ("filename", "../fuel.pdf", "Invalid filename"),
        ("filename", "folder\\fuel.pdf", "Invalid filename"),
        ("format", "exe", "Unsupported format"),
        ("filename", "fuel.csv", "Filename and format mismatch"),
    ],
)
def test_invalid_dataset_fields(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
    field: str,
    value: Any,
    message: str,
) -> None:
    """Reject invalid dataset field values."""

    valid_dataset[field] = value

    config_path = write_config(tmp_path, [valid_dataset])

    with pytest.raises(ValueError, match=message):
        load_sources(config_path)


def test_duplicate_dataset_ids(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
) -> None:
    """Reject duplicate dataset identifiers."""

    second_dataset = valid_dataset.copy()
    second_dataset["filename"] = "another_file.pdf"

    config_path = write_config(
        tmp_path,
        [valid_dataset, second_dataset],
    )

    with pytest.raises(ValueError, match="Duplicate dataset ID"):
        load_sources(config_path)


def test_duplicate_filenames(
    tmp_path: Path,
    valid_dataset: dict[str, Any],
) -> None:
    """Reject duplicate filenames regardless of case."""

    second_dataset = valid_dataset.copy()
    second_dataset["id"] = "another_dataset"
    second_dataset["filename"] = valid_dataset["filename"].upper()

    config_path = write_config(
        tmp_path,
        [valid_dataset, second_dataset],
    )

    with pytest.raises(ValueError, match="Duplicate filename"):
        load_sources(config_path)
