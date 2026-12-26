import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest

from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.validation.cpi_source import (
    load_cpi_metadata,
    validate_cpi_source,
)


@pytest.fixture
def source() -> DatasetSource:
    """Create a registered CPI dataset."""

    return DatasetSource(
        id="cpi_history_202611",
        year=2026,
        url="https://example.com/cpi_history.zip",
        filename="cpi_history_202611.zip",
        format="zip",
    )


@pytest.fixture
def archive_path(
    tmp_path: Path,
    source: DatasetSource,
) -> Path:
    """Create a valid synthetic ZIP archive."""

    path = tmp_path / source.filename

    with ZipFile(path, "w") as archive:
        archive.writestr(
            "cpi_history.xlsx",
            b"Synthetic workbook content",
        )

    return path


@pytest.fixture
def metadata(
    archive_path: Path,
    source: DatasetSource,
) -> dict[str, Any]:
    """Create valid CPI acquisition metadata."""

    return {
        "source_url": source.url,
        "filename": source.filename,
        "file_size_bytes": archive_path.stat().st_size,
        "sha256": calculate_checksum(archive_path),
        "processed_at": "2026-12-26T10:00:00+00:00",
        "downloaded": False,
        "dataset_id": source.id,
        "year": source.year,
        "source_group": "inflation",
        "format": "zip",
        "acquisition_method": "local_reuse",
        "validation_status": "passed",
        "checksum_algorithm": "SHA-256",
    }


def get_metadata_path(
    archive_path: Path,
) -> Path:
    """Return the acquisition metadata path."""

    return archive_path.with_name(archive_path.name + ".metadata.json")


def write_metadata(
    archive_path: Path,
    metadata: Any,
) -> Path:
    """Write synthetic acquisition metadata."""

    path = get_metadata_path(archive_path)

    path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def valid_archive(
    archive_path: Path,
    metadata: dict[str, Any],
) -> Path:
    """Create an archive with valid acquisition metadata."""

    write_metadata(
        archive_path,
        metadata,
    )

    return archive_path


# Valid source and metadata


def test_load_valid_metadata(
    valid_archive: Path,
    metadata: dict[str, Any],
) -> None:
    assert load_cpi_metadata(valid_archive) == metadata


def test_validate_valid_source(
    valid_archive: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    result = validate_cpi_source(
        valid_archive,
        source,
    )

    assert result == metadata


def test_validation_preserves_archive(
    valid_archive: Path,
    source: DatasetSource,
) -> None:
    original = valid_archive.read_bytes()

    validate_cpi_source(
        valid_archive,
        source,
    )

    assert valid_archive.read_bytes() == original


def test_validation_preserves_metadata(
    valid_archive: Path,
    source: DatasetSource,
) -> None:
    path = get_metadata_path(valid_archive)
    original = path.read_bytes()

    validate_cpi_source(
        valid_archive,
        source,
    )

    assert path.read_bytes() == original


# Metadata loading failures


def test_missing_metadata(
    archive_path: Path,
) -> None:
    with pytest.raises(
        FileNotFoundError,
        match="CPI acquisition metadata not found",
    ):
        load_cpi_metadata(archive_path)


def test_invalid_metadata_json(
    archive_path: Path,
) -> None:
    path = get_metadata_path(archive_path)

    path.write_text(
        "Invalid JSON",
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        load_cpi_metadata(archive_path)


@pytest.mark.parametrize(
    "invalid_metadata",
    [
        [],
        None,
    ],
)
def test_metadata_not_object(
    archive_path: Path,
    invalid_metadata: Any,
) -> None:
    write_metadata(
        archive_path,
        invalid_metadata,
    )

    with pytest.raises(
        ValueError,
        match="must be a JSON object",
    ):
        load_cpi_metadata(archive_path)


# Archive validation failures


def test_unsupported_source_format(
    valid_archive: Path,
    source: DatasetSource,
) -> None:
    invalid_source = replace(
        source,
        format="pdf",
    )

    with pytest.raises(
        ValueError,
        match="requires a ZIP dataset",
    ):
        validate_cpi_source(
            valid_archive,
            invalid_source,
        )


def test_archive_filename_mismatch(
    valid_archive: Path,
    source: DatasetSource,
) -> None:
    invalid_source = replace(
        source,
        filename="incorrect.zip",
    )

    with pytest.raises(
        ValueError,
        match="CPI archive filename mismatch",
    ):
        validate_cpi_source(
            valid_archive,
            invalid_source,
        )


def test_missing_archive(
    tmp_path: Path,
    source: DatasetSource,
) -> None:
    path = tmp_path / source.filename

    with pytest.raises(FileNotFoundError):
        validate_cpi_source(
            path,
            source,
        )


def test_corrupted_archive(
    valid_archive: Path,
    source: DatasetSource,
) -> None:
    valid_archive.write_bytes(b"Invalid ZIP archive")

    with pytest.raises(
        ValueError,
        match="Invalid ZIP",
    ):
        validate_cpi_source(
            valid_archive,
            source,
        )


# Metadata field mismatches


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("dataset_id", "incorrect_dataset"),
        ("year", 2025),
        ("year", "2026"),
        ("year", 2026.0),
        ("year", True),
        ("source_url", "https://example.com/wrong.zip"),
        ("filename", "incorrect.zip"),
        ("source_group", "fuel_prices"),
        ("format", "pdf"),
        ("validation_status", "failed"),
        ("checksum_algorithm", "MD5"),
    ],
)
def test_metadata_field_mismatch(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
    field: str,
    invalid_value: Any,
) -> None:
    metadata[field] = invalid_value

    write_metadata(
        archive_path,
        metadata,
    )

    with pytest.raises(
        ValueError,
        match=f"CPI metadata mismatch for {field}",
    ):
        validate_cpi_source(
            archive_path,
            source,
        )


# File size verification


@pytest.mark.parametrize(
    "invalid_size",
    [
        -1,
        "100",
        None,
    ],
)
def test_invalid_file_size(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
    invalid_size: Any,
) -> None:
    metadata["file_size_bytes"] = invalid_size

    write_metadata(
        archive_path,
        metadata,
    )

    with pytest.raises(
        ValueError,
        match="CPI archive size mismatch",
    ):
        validate_cpi_source(
            archive_path,
            source,
        )


# Checksum verification


def test_incorrect_checksum(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    metadata["sha256"] = "0" * 64

    write_metadata(
        archive_path,
        metadata,
    )

    with pytest.raises(
        ValueError,
        match="CPI archive checksum mismatch",
    ):
        validate_cpi_source(
            archive_path,
            source,
        )


def test_missing_checksum(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    del metadata["sha256"]

    write_metadata(
        archive_path,
        metadata,
    )

    with pytest.raises(
        ValueError,
        match="CPI archive checksum mismatch",
    ):
        validate_cpi_source(
            archive_path,
            source,
        )


def test_modified_archive_checksum(
    valid_archive: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    original_checksum = metadata["sha256"]
    original_size = valid_archive.stat().st_size

    with ZipFile(valid_archive, "w") as archive:
        archive.writestr(
            "cpi_history.xlsx",
            b"Xynthetic workbook content",
        )

    assert valid_archive.stat().st_size == original_size

    assert calculate_checksum(valid_archive) != original_checksum

    with pytest.raises(
        ValueError,
        match="CPI archive checksum mismatch",
    ):
        validate_cpi_source(
            valid_archive,
            source,
        )


# Acquisition method validation


@pytest.mark.parametrize(
    "method",
    [
        "local_reuse",
        "remote_download",
    ],
)
def test_valid_acquisition_method(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
    method: str,
) -> None:
    metadata["acquisition_method"] = method
    metadata["downloaded"] = method == "remote_download"

    write_metadata(
        archive_path,
        metadata,
    )

    result = validate_cpi_source(
        archive_path,
        source,
    )

    assert result["acquisition_method"] == method


@pytest.mark.parametrize(
    "method",
    [
        "unknown",
        None,
    ],
)
def test_invalid_acquisition_method(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
    method: Any,
) -> None:
    metadata["acquisition_method"] = method

    write_metadata(
        archive_path,
        metadata,
    )

    with pytest.raises(
        ValueError,
        match="Invalid CPI acquisition method",
    ):
        validate_cpi_source(
            archive_path,
            source,
        )
