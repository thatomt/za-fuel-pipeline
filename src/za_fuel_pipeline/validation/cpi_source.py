import json
import logging
from pathlib import Path
from typing import Any

from za_fuel_pipeline.extract.archive import validate_zip
from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.extract.source_registry import DatasetSource

logger = logging.getLogger(__name__)


def load_cpi_metadata(
    archive_path: Path,
) -> dict[str, Any]:
    """Load acquisition metadata associated with a CPI archive."""

    metadata_path = archive_path.with_name(archive_path.name + ".metadata.json")

    if not metadata_path.is_file():
        raise FileNotFoundError(f"CPI acquisition metadata not found: {metadata_path}")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    if not isinstance(metadata, dict):
        raise ValueError("CPI acquisition metadata must be a JSON object.")

    return metadata


def validate_cpi_source(
    archive_path: Path,
    source: DatasetSource,
) -> dict[str, Any]:
    """Validate a CPI archive and its acquisition metadata."""

    if source.format != "zip":
        raise ValueError("CPI source validation requires a ZIP dataset.")

    if archive_path.name != source.filename:
        raise ValueError(
            f"CPI archive filename mismatch: "
            f"expected {source.filename}, "
            f"received {archive_path.name}."
        )

    validate_zip(archive_path)

    metadata = load_cpi_metadata(archive_path)

    expected_fields = {
        "dataset_id": source.id,
        "year": source.year,
        "source_url": source.url,
        "filename": source.filename,
        "source_group": "inflation",
        "format": "zip",
        "validation_status": "passed",
        "checksum_algorithm": "SHA-256",
    }

    for field, expected in expected_fields.items():
        actual = metadata.get(field)

        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(
                f"CPI metadata mismatch for {field}: "
                f"expected {expected!r}, "
                f"received {actual!r}."
            )

    recorded_size = metadata.get("file_size_bytes")
    actual_size = archive_path.stat().st_size

    if type(recorded_size) is not int or recorded_size != actual_size:
        raise ValueError(
            f"CPI archive size mismatch: "
            f"expected {recorded_size}, "
            f"received {actual_size}."
        )

    recorded_checksum = metadata.get("sha256")
    actual_checksum = calculate_checksum(archive_path)

    if recorded_checksum != actual_checksum:
        raise ValueError(f"CPI archive checksum mismatch: {archive_path.name}")

    acquisition_method = metadata.get("acquisition_method")

    if acquisition_method not in (
        "remote_download",
        "local_reuse",
    ):
        raise ValueError("Invalid CPI acquisition method.")

    logger.info(
        "CPI source validation passed: %s",
        source.id,
    )

    return metadata
