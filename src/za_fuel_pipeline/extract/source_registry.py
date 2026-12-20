"""Load and validate registered data sources."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatasetSource:
    """Represent a registered source dataset."""

    id: str
    year: int
    url: str
    filename: str
    format: str


def load_sources(
    config_path: Path,
    source_group: str = "fuel_prices",
) -> list[DatasetSource]:
    """Load and validate datasets from the source registry."""

    if not config_path.is_file():
        raise FileNotFoundError(f"Source registry not found: {config_path}")

    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config, dict):
        raise ValueError("Source registry must be a JSON object.")

    if source_group not in config:
        raise ValueError(f"Unknown source group: {source_group}")

    group = config[source_group]

    if not isinstance(group, dict):
        raise ValueError("Invalid source group configuration.")

    datasets = group.get("datasets")

    if not isinstance(datasets, list) or not datasets:
        raise ValueError(f"No datasets registered for {source_group}")

    sources: list[DatasetSource] = []
    seen_ids: set[str] = set()
    seen_filenames: set[str] = set()

    required_fields = {
        "id",
        "year",
        "url",
        "filename",
        "format",
    }

    for dataset in datasets:
        if not isinstance(dataset, dict):
            raise ValueError("Dataset must be a JSON object.")

        missing_fields = required_fields - dataset.keys()

        if missing_fields:
            raise ValueError(f"Missing dataset fields: {sorted(missing_fields)}")

        for field in ("id", "url", "filename", "format"):
            value = dataset[field]

            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid dataset field: {field}")

        if type(dataset["year"]) is not int:
            raise ValueError("Dataset year must be an integer.")

        source = DatasetSource(
            id=dataset["id"],
            year=dataset["year"],
            url=dataset["url"],
            filename=dataset["filename"],
            format=dataset["format"],
        )

        if not 1900 <= source.year <= 2100:
            raise ValueError(f"Invalid dataset year: {source.year}")

        parsed_url = urlparse(source.url)

        if parsed_url.scheme != "https" or not parsed_url.hostname:
            raise ValueError(f"Invalid source URL: {source.url}")

        if (
            "/" in source.filename
            or "\\" in source.filename
            or ":" in source.filename
            or source.filename in {".", ".."}
        ):
            raise ValueError(f"Invalid filename: {source.filename}")

        if source.format not in {"pdf", "csv", "xlsx", "zip"}:
            raise ValueError(f"Unsupported format: {source.format}")

        if Path(source.filename).suffix.lower() != f".{source.format}":
            raise ValueError(f"Filename and format mismatch: {source.filename}")

        if source.id in seen_ids:
            raise ValueError(f"Duplicate dataset ID: {source.id}")

        filename_key = source.filename.casefold()

        if filename_key in seen_filenames:
            raise ValueError(f"Duplicate filename: {source.filename}")

        seen_ids.add(source.id)
        seen_filenames.add(filename_key)

        sources.append(source)

    logger.info(
        "Loaded %s datasets from %s",
        len(sources),
        source_group,
    )

    return sources
