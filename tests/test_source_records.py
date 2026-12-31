import json
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any

import pytest

from za_fuel_pipeline.database.schema import dim_source
from za_fuel_pipeline.database.source_records import (
    SourceDefinition,
    SourceDimensionRecord,
    build_source_record,
    collect_source_records,
    extract_source_record,
    load_source_definitions,
    merge_source_records,
    validate_source_checksum,
    validate_source_dimension,
    validate_source_filename,
    validate_source_record,
    validate_source_url,
    validate_text,
)
from za_fuel_pipeline.extract.source_registry import DatasetSource

CHECKSUM_A = "a" * 64
CHECKSUM_B = "b" * 64


@pytest.fixture
def fuel_definition() -> SourceDefinition:
    return SourceDefinition(
        dataset=DatasetSource(
            id="fuel_price_history_2024",
            year=2024,
            url="https://example.org/fuel_2024.pdf",
            filename="fuel_2024.pdf",
            format="pdf",
        ),
        source_group="fuel_prices",
        provider="Department of Mineral and Petroleum Resources",
        provider_abbreviation="DMPR",
        country="South Africa",
        frequency="monthly",
    )


@pytest.fixture
def cpi_definition() -> SourceDefinition:
    return SourceDefinition(
        dataset=DatasetSource(
            id="cpi_history_202611",
            year=2026,
            url="https://example.org/cpi.zip",
            filename="cpi.zip",
            format="zip",
        ),
        source_group="inflation",
        provider="Statistics South Africa",
        provider_abbreviation="Stats SA",
        country="South Africa",
        frequency="monthly",
    )


@pytest.fixture
def fuel_record(
    fuel_definition: SourceDefinition,
) -> SourceDimensionRecord:
    return build_source_record(
        fuel_definition,
        CHECKSUM_A,
    )


@pytest.fixture
def cpi_record(
    cpi_definition: SourceDefinition,
) -> SourceDimensionRecord:
    return build_source_record(
        cpi_definition,
        CHECKSUM_B,
    )


@pytest.fixture
def definitions(
    fuel_definition: SourceDefinition,
    cpi_definition: SourceDefinition,
) -> dict[str, SourceDefinition]:
    return {
        fuel_definition.dataset.id: fuel_definition,
        cpi_definition.dataset.id: cpi_definition,
    }


@pytest.fixture
def fuel_observation() -> dict[str, Any]:
    return {
        "source_dataset_id": "fuel_price_history_2024",
        "source_file": "fuel_2024.pdf",
        "source_url": "https://example.org/fuel_2024.pdf",
        "source_sha256": CHECKSUM_A,
    }


@pytest.fixture
def cpi_observation() -> dict[str, Any]:
    return {
        "source_dataset_id": "cpi_history_202611",
        "source_file": "cpi.zip",
        "source_url": "https://example.org/cpi.zip",
        "source_sha256": CHECKSUM_B,
    }


@pytest.fixture
def source_config() -> dict[str, Any]:
    return {
        "fuel_prices": {
            "provider": "Department of Mineral and Petroleum Resources",
            "abbreviation": "DMPR",
            "country": "South Africa",
            "frequency": "monthly",
            "datasets": [
                {
                    "id": "fuel_price_history_2024",
                    "year": 2024,
                    "url": "https://example.org/fuel_2024.pdf",
                    "filename": "fuel_2024.pdf",
                    "format": "pdf",
                }
            ],
        },
        "inflation": {
            "provider": "Statistics South Africa",
            "abbreviation": "Stats SA",
            "country": "South Africa",
            "frequency": "monthly",
            "datasets": [
                {
                    "id": "cpi_history_202611",
                    "year": 2026,
                    "url": "https://example.org/cpi.zip",
                    "filename": "cpi.zip",
                    "format": "zip",
                }
            ],
        },
    }


def write_config(
    tmp_path: Path,
    config: Any,
) -> Path:
    path = tmp_path / "sources.json"

    path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    return path


# Text validation


@pytest.mark.parametrize(
    "value",
    ["DMPR", "Stats SA", "South Africa", "monthly"],
)
def test_valid_text(value: str) -> None:
    validate_text(value, "example")


@pytest.mark.parametrize(
    "value",
    ["", " ", "\t", None, 123, True],
)
def test_invalid_text(value: Any) -> None:
    with pytest.raises(ValueError, match="nonempty text"):
        validate_text(value, "example")


@pytest.mark.parametrize(
    "value",
    [" DMPR", "DMPR ", "\tDMPR", "DMPR\n"],
)
def test_surrounding_whitespace(value: str) -> None:
    with pytest.raises(ValueError, match="whitespace"):
        validate_text(value, "example")


def test_null_character_is_rejected() -> None:
    with pytest.raises(ValueError, match="null characters"):
        validate_text("DM\x00PR", "example")


def test_text_length_limit() -> None:
    validate_text("a" * 10, "example", 10)

    with pytest.raises(ValueError, match="exceeds"):
        validate_text("a" * 11, "example", 10)


# URL validation


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/file.pdf",
        "https://example.org:443/file.pdf",
        "https://example.org/fuel%20prices.pdf",
        "https://example.org/download?id=123",
    ],
)
def test_valid_source_urls(url: str) -> None:
    validate_source_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/file.pdf",
        "ftp://example.org/file.pdf",
        "https://",
        "file.pdf",
        "https:///file.pdf",
    ],
)
def test_invalid_source_urls(url: str) -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        validate_source_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/fuel prices.pdf",
        "https://example.org/fuel\tprices.pdf",
    ],
)
def test_url_whitespace(url: str) -> None:
    with pytest.raises(ValueError, match="whitespace"):
        validate_source_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org:invalid/file.pdf",
        "https://example.org:99999/file.pdf",
        "https://[invalid/file.pdf",
    ],
)
def test_malformed_urls(url: str) -> None:
    with pytest.raises(ValueError, match="Invalid source URL"):
        validate_source_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://user@example.org/file.pdf",
        "https://user:password@example.org/file.pdf",
    ],
)
def test_url_credentials_are_rejected(url: str) -> None:
    with pytest.raises(ValueError, match="credentials"):
        validate_source_url(url)


def test_url_fragment_is_rejected() -> None:
    with pytest.raises(ValueError, match="fragment"):
        validate_source_url("https://example.org/file.pdf#section")


# Filename validation


@pytest.mark.parametrize(
    ("filename", "source_format"),
    [
        ("fuel.pdf", "pdf"),
        ("FUEL.PDF", "pdf"),
        ("cpi.zip", "zip"),
        ("data.xlsx", "xlsx"),
        ("data.csv", "csv"),
        ("fuel prices.pdf", "pdf"),
    ],
)
def test_valid_source_filenames(
    filename: str,
    source_format: str,
) -> None:
    validate_source_filename(filename, source_format)


@pytest.mark.parametrize(
    "filename",
    [
        ".",
        "..",
        "../fuel.pdf",
        "folder/fuel.pdf",
        "folder\\fuel.pdf",
        "C:\\fuel.pdf",
    ],
)
def test_filename_paths_are_rejected(filename: str) -> None:
    with pytest.raises(ValueError, match="directory path"):
        validate_source_filename(filename, "pdf")


@pytest.mark.parametrize(
    ("filename", "source_format"),
    [
        ("fuel.csv", "pdf"),
        ("fuel", "pdf"),
        ("cpi.pdf", "zip"),
    ],
)
def test_filename_extension_mismatch(
    filename: str,
    source_format: str,
) -> None:
    with pytest.raises(ValueError, match="extension"):
        validate_source_filename(filename, source_format)


@pytest.mark.parametrize(
    "source_format",
    ["exe", "html", "json", "PDF", ""],
)
def test_unsupported_source_formats(
    source_format: str,
) -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        validate_source_filename("fuel.pdf", source_format)


# Checksum validation


@pytest.mark.parametrize(
    "checksum",
    [
        CHECKSUM_A,
        CHECKSUM_B,
        "0" * 64,
        "0123456789abcdef" * 4,
    ],
)
def test_valid_checksums(checksum: str) -> None:
    validate_source_checksum(checksum)


@pytest.mark.parametrize(
    "checksum",
    [
        "",
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        "a" * 64 + "\n",
        None,
        123,
    ],
)
def test_invalid_checksums(checksum: Any) -> None:
    with pytest.raises(ValueError, match="64 lowercase"):
        validate_source_checksum(checksum)


# Source record generation


def test_fuel_record_generation(
    fuel_record: SourceDimensionRecord,
) -> None:
    assert fuel_record.dataset_id == "fuel_price_history_2024"
    assert fuel_record.source_group == "fuel_prices"
    assert fuel_record.provider_abbreviation == "DMPR"
    assert fuel_record.dataset_year == 2024
    assert fuel_record.source_format == "pdf"
    assert fuel_record.source_sha256 == CHECKSUM_A


def test_cpi_record_generation(
    cpi_record: SourceDimensionRecord,
) -> None:
    assert cpi_record.dataset_id == "cpi_history_202611"
    assert cpi_record.source_group == "inflation"
    assert cpi_record.provider_abbreviation == "Stats SA"
    assert cpi_record.dataset_year == 2026
    assert cpi_record.source_format == "zip"


def test_business_key(
    fuel_record: SourceDimensionRecord,
) -> None:
    assert fuel_record.business_key == (
        "fuel_price_history_2024",
        CHECKSUM_A,
    )


def test_record_is_immutable(
    fuel_record: SourceDimensionRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        fuel_record.dataset_year = 2025  # type: ignore[misc]


def test_record_dictionary_is_independent(
    fuel_record: SourceDimensionRecord,
) -> None:
    values = fuel_record.to_dict()
    values["dataset_year"] = 2025

    assert fuel_record.dataset_year == 2024


def test_schema_compatibility(
    fuel_record: SourceDimensionRecord,
) -> None:
    generated_columns = {
        "source_key",
        "created_at",
    }

    assert set(fuel_record.to_dict()) == (
        set(dim_source.columns.keys()) - generated_columns
    )


def test_valid_source_record(
    fuel_record: SourceDimensionRecord,
) -> None:
    validate_source_record(fuel_record)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("dataset_id", ""),
        ("dataset_id", "a" * 151),
        ("source_group", "unknown"),
        ("provider", ""),
        ("provider", "a" * 201),
        ("provider_abbreviation", ""),
        ("provider_abbreviation", "a" * 31),
        ("country", "United Kingdom"),
        ("frequency", "daily"),
        ("dataset_year", 1899),
        ("dataset_year", 2101),
        ("dataset_year", True),
        ("dataset_year", 2024.0),
        ("source_file", ""),
        ("source_file", "../fuel.pdf"),
        ("source_file", "a" * 256 + ".pdf"),
        ("source_url", "http://example.org/fuel.pdf"),
        ("source_format", "exe"),
        ("source_format", "csv"),
        ("source_sha256", "invalid"),
    ],
)
def test_invalid_source_record(
    fuel_record: SourceDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    record = replace(
        fuel_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError):
        validate_source_record(record)


@pytest.mark.parametrize("year", [1900, 2100])
def test_dataset_year_boundaries(
    fuel_record: SourceDimensionRecord,
    year: int,
) -> None:
    validate_source_record(replace(fuel_record, dataset_year=year))


def test_build_rejects_invalid_checksum(
    fuel_definition: SourceDefinition,
) -> None:
    with pytest.raises(ValueError, match="64 lowercase"):
        build_source_record(
            fuel_definition,
            "invalid",
        )


# Source registry loading


def test_load_source_definitions(
    tmp_path: Path,
    source_config: dict[str, Any],
) -> None:
    path = write_config(tmp_path, source_config)

    definitions = load_source_definitions(path)

    assert set(definitions) == {
        "fuel_price_history_2024",
        "cpi_history_202611",
    }

    assert definitions["fuel_price_history_2024"].provider_abbreviation == "DMPR"

    assert definitions["cpi_history_202611"].source_group == "inflation"


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_source_definitions(tmp_path / "missing.json")


def test_invalid_json_config(tmp_path: Path) -> None:
    path = tmp_path / "sources.json"
    path.write_text("{invalid", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        load_source_definitions(path)


@pytest.mark.parametrize("config", [[], None, "invalid"])
def test_invalid_config_structure(
    tmp_path: Path,
    config: Any,
) -> None:
    path = write_config(tmp_path, config)

    with pytest.raises(ValueError, match="must be an object"):
        load_source_definitions(path)


@pytest.mark.parametrize(
    "source_group",
    ["fuel_prices", "inflation"],
)
def test_missing_source_group(
    tmp_path: Path,
    source_config: dict[str, Any],
    source_group: str,
) -> None:
    del source_config[source_group]

    path = write_config(tmp_path, source_config)

    with pytest.raises(ValueError, match="source group"):
        load_source_definitions(path)


def test_invalid_source_group_structure(
    tmp_path: Path,
    source_config: dict[str, Any],
) -> None:
    source_config["fuel_prices"] = []

    path = write_config(tmp_path, source_config)

    with pytest.raises(ValueError, match="source group"):
        load_source_definitions(path)


@pytest.mark.parametrize(
    "field_name",
    ["provider", "abbreviation", "country", "frequency"],
)
def test_missing_provider_metadata(
    tmp_path: Path,
    source_config: dict[str, Any],
    field_name: str,
) -> None:
    del source_config["fuel_prices"][field_name]

    path = write_config(tmp_path, source_config)

    with pytest.raises(ValueError, match=field_name):
        load_source_definitions(path)


@pytest.mark.parametrize("value", ["", " ", None, 123])
def test_invalid_provider_metadata(
    tmp_path: Path,
    source_config: dict[str, Any],
    value: Any,
) -> None:
    source_config["fuel_prices"]["provider"] = value

    path = write_config(tmp_path, source_config)

    with pytest.raises(ValueError, match="provider"):
        load_source_definitions(path)


def test_duplicate_dataset_ids_across_groups(
    tmp_path: Path,
    source_config: dict[str, Any],
) -> None:
    source_config["inflation"]["datasets"][0]["id"] = "fuel_price_history_2024"

    path = write_config(tmp_path, source_config)

    with pytest.raises(ValueError, match="Duplicate dataset"):
        load_source_definitions(path)


# Observation provenance


def test_extract_fuel_source(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
    fuel_record: SourceDimensionRecord,
) -> None:
    assert (
        extract_source_record(
            fuel_observation,
            definitions,
            "fuel_prices",
        )
        == fuel_record
    )


def test_extract_cpi_source(
    cpi_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
    cpi_record: SourceDimensionRecord,
) -> None:
    assert (
        extract_source_record(
            cpi_observation,
            definitions,
            "inflation",
        )
        == cpi_record
    )


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    [
        ("source_dataset_id", None, "no source dataset ID"),
        ("source_dataset_id", "", "no source dataset ID"),
        ("source_dataset_id", 123, "no source dataset ID"),
        ("source_dataset_id", "unknown", "Unregistered"),
        ("source_file", "wrong.pdf", "filename mismatch"),
        ("source_file", None, "filename mismatch"),
        ("source_url", "https://wrong.org", "URL mismatch"),
        ("source_url", None, "URL mismatch"),
        ("source_sha256", None, "Missing source checksum"),
        ("source_sha256", 123, "Missing source checksum"),
        ("source_sha256", "invalid", "64 lowercase"),
    ],
)
def test_invalid_observation_provenance(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
    field_name: str,
    value: Any,
    message: str,
) -> None:
    fuel_observation[field_name] = value

    with pytest.raises(ValueError, match=message):
        extract_source_record(
            fuel_observation,
            definitions,
            "fuel_prices",
        )


@pytest.mark.parametrize(
    "field_name",
    [
        "source_dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
    ],
)
def test_missing_observation_fields(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
    field_name: str,
) -> None:
    del fuel_observation[field_name]

    with pytest.raises(ValueError):
        extract_source_record(
            fuel_observation,
            definitions,
            "fuel_prices",
        )


def test_source_group_mismatch(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
) -> None:
    with pytest.raises(ValueError, match="group mismatch"):
        extract_source_record(
            fuel_observation,
            definitions,
            "inflation",
        )


def test_unsupported_observation_group(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
) -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        extract_source_record(
            fuel_observation,
            definitions,
            "unknown",
        )


# Source collection and deduplication


def test_collect_duplicate_observations(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
    fuel_record: SourceDimensionRecord,
) -> None:
    records = collect_source_records(
        [fuel_observation] * 84,
        definitions,
        "fuel_prices",
    )

    assert records == [fuel_record]


def test_collect_multiple_dataset_versions(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
) -> None:
    second_version = {
        **fuel_observation,
        "source_sha256": CHECKSUM_B,
    }

    records = collect_source_records(
        [second_version, fuel_observation, fuel_observation],
        definitions,
        "fuel_prices",
    )

    assert len(records) == 2
    assert records[0].source_sha256 == CHECKSUM_A
    assert records[1].source_sha256 == CHECKSUM_B


def test_collect_accepts_iterators(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
) -> None:
    records = collect_source_records(
        iter([fuel_observation, fuel_observation]),
        definitions,
        "fuel_prices",
    )

    assert len(records) == 1


def test_collect_empty_observations(
    definitions: dict[str, SourceDefinition],
) -> None:
    assert (
        collect_source_records(
            [],
            definitions,
            "fuel_prices",
        )
        == []
    )


def test_collect_unsupported_group(
    definitions: dict[str, SourceDefinition],
) -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        collect_source_records(
            [],
            definitions,
            "unknown",
        )


def test_collect_rejects_invalid_observation(
    fuel_observation: dict[str, Any],
    definitions: dict[str, SourceDefinition],
) -> None:
    invalid = {
        **fuel_observation,
        "source_sha256": "invalid",
    }

    with pytest.raises(ValueError):
        collect_source_records(
            [fuel_observation, invalid],
            definitions,
            "fuel_prices",
        )


# Source version merging


def test_merge_fuel_and_cpi_sources(
    fuel_record: SourceDimensionRecord,
    cpi_record: SourceDimensionRecord,
) -> None:
    records = merge_source_records(
        [fuel_record],
        [cpi_record],
    )

    assert records == [
        cpi_record,
        fuel_record,
    ]


def test_merge_deduplicates_identical_versions(
    fuel_record: SourceDimensionRecord,
) -> None:
    assert merge_source_records(
        [fuel_record, fuel_record],
        [fuel_record],
    ) == [fuel_record]


def test_merge_preserves_distinct_versions(
    fuel_record: SourceDimensionRecord,
) -> None:
    second_version = replace(
        fuel_record,
        source_sha256=CHECKSUM_B,
    )

    records = merge_source_records(
        [fuel_record],
        [second_version],
    )

    assert len(records) == 2
    assert records[0].business_key != records[1].business_key


def test_merge_conflicting_metadata(
    fuel_record: SourceDimensionRecord,
) -> None:
    conflicting = replace(
        fuel_record,
        provider="Different provider",
    )

    with pytest.raises(ValueError, match="Conflicting"):
        merge_source_records(
            [fuel_record],
            [conflicting],
        )


def test_merge_rejects_invalid_record(
    fuel_record: SourceDimensionRecord,
) -> None:
    invalid = replace(
        fuel_record,
        source_sha256="invalid",
    )

    with pytest.raises(ValueError):
        merge_source_records([invalid])


def test_merge_empty_collections() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        merge_source_records([], [])


def test_merge_without_collections() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        merge_source_records()


def test_merge_is_deterministic(
    fuel_record: SourceDimensionRecord,
    cpi_record: SourceDimensionRecord,
) -> None:
    assert merge_source_records(
        [fuel_record],
        [cpi_record],
    ) == merge_source_records(
        [cpi_record],
        [fuel_record],
    )


# Complete source dimension validation


def test_valid_source_dimension(
    fuel_record: SourceDimensionRecord,
    cpi_record: SourceDimensionRecord,
) -> None:
    validate_source_dimension([fuel_record, cpi_record])


def test_empty_source_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_source_dimension([])


def test_duplicate_source_versions(
    fuel_record: SourceDimensionRecord,
) -> None:
    with pytest.raises(ValueError, match="Duplicate source"):
        validate_source_dimension([fuel_record, fuel_record])


def test_dimension_accepts_multiple_versions(
    fuel_record: SourceDimensionRecord,
) -> None:
    second_version = replace(
        fuel_record,
        source_sha256=CHECKSUM_B,
    )

    validate_source_dimension([fuel_record, second_version])


def test_dimension_rejects_invalid_record(
    fuel_record: SourceDimensionRecord,
) -> None:
    invalid = replace(
        fuel_record,
        source_sha256="invalid",
    )

    with pytest.raises(ValueError):
        validate_source_dimension([invalid])
