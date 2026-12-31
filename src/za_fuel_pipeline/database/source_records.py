"""Source dimension record generation and provenance validation."""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
    load_sources,
)

SUPPORTED_SOURCE_GROUPS = (
    "fuel_prices",
    "inflation",
)

SUPPORTED_SOURCE_FORMATS = frozenset({"pdf", "zip", "xlsx", "csv"})

SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class SourceDimensionRecord:
    """Represent a versioned source dataset."""

    dataset_id: str
    source_group: str
    provider: str
    provider_abbreviation: str
    country: str
    frequency: str
    dataset_year: int
    source_file: str
    source_url: str
    source_format: str
    source_sha256: str

    @property
    def business_key(self) -> tuple[str, str]:
        """Return the unique dataset version identifier."""

        return self.dataset_id, self.source_sha256

    def to_dict(self) -> dict[str, Any]:
        """Return database-compatible insertion values."""

        return asdict(self)


@dataclass(frozen=True)
class SourceDefinition:
    """Combine a registered dataset with provider metadata."""

    dataset: DatasetSource
    source_group: str
    provider: str
    provider_abbreviation: str
    country: str
    frequency: str


def validate_text(
    value: str,
    field_name: str,
    max_length: int | None = None,
) -> None:
    """Validate required text fields."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be nonempty text.")

    if value != value.strip():
        raise ValueError(f"{field_name} must not contain surrounding whitespace.")

    if "\x00" in value:
        raise ValueError(f"{field_name} must not contain null characters.")

    if max_length is not None and len(value) > max_length:
        raise ValueError(f"{field_name} exceeds {max_length} characters.")


def validate_source_url(value: str) -> None:
    """Validate an HTTPS source URL."""

    validate_text(value, "source_url")

    if any(character.isspace() for character in value):
        raise ValueError("Source URL must not contain whitespace.")

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid source URL.") from exc

    if parsed.scheme != "https" or not hostname:
        raise ValueError("Source URL must be a valid HTTPS URL.")

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Source URL must not contain credentials.")

    if parsed.fragment:
        raise ValueError("Source URL must not contain a fragment.")


def validate_source_filename(
    filename: str,
    source_format: str,
) -> None:
    """Validate the source filename and file extension."""

    validate_text(filename, "source_file", 255)

    if filename in {".", ".."} or any(character in filename for character in "/\\:"):
        raise ValueError("Source filename must not contain a directory path.")

    if source_format not in SUPPORTED_SOURCE_FORMATS:
        raise ValueError(f"Unsupported source format: {source_format}.")

    if Path(filename).suffix.lower() != f".{source_format}":
        raise ValueError("Source filename extension does not match source format.")


def validate_source_checksum(value: str) -> None:
    """Validate a lowercase SHA-256 checksum."""

    if not isinstance(value, str) or SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError(
            "Source checksum must contain 64 lowercase hexadecimal characters."
        )


def validate_source_record(
    record: SourceDimensionRecord,
) -> None:
    """Validate a complete source dimension record."""

    validate_text(record.dataset_id, "dataset_id", 150)
    validate_text(record.source_group, "source_group", 50)
    validate_text(record.provider, "provider", 200)
    validate_text(
        record.provider_abbreviation,
        "provider_abbreviation",
        30,
    )
    validate_text(record.country, "country", 100)
    validate_text(record.frequency, "frequency", 20)
    validate_text(record.source_format, "source_format", 10)

    if record.source_group not in SUPPORTED_SOURCE_GROUPS:
        raise ValueError(f"Unsupported source group: {record.source_group}.")

    if record.country != "South Africa":
        raise ValueError("Source country must be South Africa.")

    if record.frequency != "monthly":
        raise ValueError("Source frequency must be monthly.")

    if type(record.dataset_year) is not int or not 1900 <= record.dataset_year <= 2100:
        raise ValueError("Dataset year must be between 1900 and 2100.")

    validate_source_filename(
        record.source_file,
        record.source_format,
    )
    validate_source_url(record.source_url)
    validate_source_checksum(record.source_sha256)


def load_source_definitions(
    config_path: Path,
) -> dict[str, SourceDefinition]:
    """Load registered datasets and their provider metadata."""

    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config, dict):
        raise ValueError("Source configuration must be an object.")

    definitions: dict[str, SourceDefinition] = {}

    for source_group in SUPPORTED_SOURCE_GROUPS:
        group = config.get(source_group)

        if not isinstance(group, dict):
            raise ValueError(f"Missing or invalid source group: {source_group}.")

        required_fields = (
            "provider",
            "abbreviation",
            "country",
            "frequency",
        )

        for field_name in required_fields:
            value = group.get(field_name)

            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid {field_name} for {source_group}.")

        datasets = load_sources(
            config_path,
            source_group=source_group,
        )

        for dataset in datasets:
            if dataset.id in definitions:
                raise ValueError(f"Duplicate dataset identifier: {dataset.id}.")

            definitions[dataset.id] = SourceDefinition(
                dataset=dataset,
                source_group=source_group,
                provider=group["provider"],
                provider_abbreviation=group["abbreviation"],
                country=group["country"],
                frequency=group["frequency"],
            )

    return definitions


def build_source_record(
    definition: SourceDefinition,
    source_sha256: str,
) -> SourceDimensionRecord:
    """Build a validated source dimension record."""

    dataset = definition.dataset

    record = SourceDimensionRecord(
        dataset_id=dataset.id,
        source_group=definition.source_group,
        provider=definition.provider,
        provider_abbreviation=definition.provider_abbreviation,
        country=definition.country,
        frequency=definition.frequency,
        dataset_year=dataset.year,
        source_file=dataset.filename,
        source_url=dataset.url,
        source_format=dataset.format,
        source_sha256=source_sha256,
    )

    validate_source_record(record)

    return record


def extract_source_record(
    observation: Mapping[str, Any],
    definitions: Mapping[str, SourceDefinition],
    source_group: str,
) -> SourceDimensionRecord:
    """Resolve an observation to its registered source version."""

    if source_group not in SUPPORTED_SOURCE_GROUPS:
        raise ValueError(f"Unsupported source group: {source_group}.")

    dataset_id = observation.get("source_dataset_id")

    if not isinstance(dataset_id, str) or not dataset_id:
        raise ValueError("Observation has no source dataset ID.")

    definition = definitions.get(dataset_id)

    if definition is None:
        raise ValueError(f"Unregistered source dataset: {dataset_id}.")

    if definition.source_group != source_group:
        raise ValueError(f"Source group mismatch for {dataset_id}.")

    dataset = definition.dataset

    if observation.get("source_file") != dataset.filename:
        raise ValueError(f"Source filename mismatch for {dataset_id}.")

    if observation.get("source_url") != dataset.url:
        raise ValueError(f"Source URL mismatch for {dataset_id}.")

    checksum = observation.get("source_sha256")

    if not isinstance(checksum, str):
        raise ValueError(f"Missing source checksum for {dataset_id}.")

    return build_source_record(definition, checksum)


def collect_source_records(
    observations: Iterable[Mapping[str, Any]],
    definitions: Mapping[str, SourceDefinition],
    source_group: str,
) -> list[SourceDimensionRecord]:
    """Collect unique source versions from observations."""

    if source_group not in SUPPORTED_SOURCE_GROUPS:
        raise ValueError(f"Unsupported source group: {source_group}.")

    records: dict[
        tuple[str, str],
        SourceDimensionRecord,
    ] = {}

    for observation in observations:
        record = extract_source_record(
            observation,
            definitions,
            source_group,
        )

        existing = records.get(record.business_key)

        if existing is not None and existing != record:
            raise ValueError(f"Conflicting source version: {record.business_key}.")

        records[record.business_key] = record

    return sorted(
        records.values(),
        key=lambda record: record.business_key,
    )


def merge_source_records(
    *collections: Iterable[SourceDimensionRecord],
) -> list[SourceDimensionRecord]:
    """Merge source records while preserving unique versions."""

    records: dict[
        tuple[str, str],
        SourceDimensionRecord,
    ] = {}

    for collection in collections:
        for record in collection:
            validate_source_record(record)

            existing = records.get(record.business_key)

            if existing is not None and existing != record:
                raise ValueError(f"Conflicting source version: {record.business_key}.")

            records[record.business_key] = record

    if not records:
        raise ValueError("Source dimension must not be empty.")

    return sorted(
        records.values(),
        key=lambda record: record.business_key,
    )


def validate_source_dimension(
    records: list[SourceDimensionRecord],
) -> None:
    """Validate source records and business key uniqueness."""

    if not records:
        raise ValueError("Source dimension must not be empty.")

    seen_keys: set[tuple[str, str]] = set()

    for record in records:
        validate_source_record(record)

        if record.business_key in seen_keys:
            raise ValueError(f"Duplicate source version: {record.business_key}.")

        seen_keys.add(record.business_key)
