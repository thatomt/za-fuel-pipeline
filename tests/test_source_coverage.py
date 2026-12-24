import json
from dataclasses import replace
from pathlib import Path

import pytest

from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.validation.source_coverage import (
    get_expected_bronze_files,
    validate_bronze_sources,
    validate_dataset_metadata,
    validate_source_coverage,
)


@pytest.fixture
def source() -> DatasetSource:
    return DatasetSource(
        id="fuel_price_history_2022",
        year=2022,
        url="https://example.com/fuel.pdf",
        filename="fuel_price_history_2022.pdf",
        format="pdf",
    )


@pytest.fixture
def config_path(
    tmp_path: Path,
    source: DatasetSource,
) -> Path:
    path = tmp_path / "sources.json"

    path.write_text(
        json.dumps(
            {
                "fuel_prices": {
                    "datasets": [
                        {
                            "id": source.id,
                            "year": source.year,
                            "url": source.url,
                            "filename": source.filename,
                            "format": source.format,
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def bronze_file(
    tmp_path: Path,
    source: DatasetSource,
) -> Path:
    pdf_path = tmp_path / source.filename
    pdf_path.write_bytes(b"%PDF-1.7\nTest PDF content")

    path = pdf_path.with_suffix(".json")

    path.write_text(
        json.dumps(
            {
                "dataset_id": source.id,
                "year": source.year,
                "source_url": source.url,
                "source_file": source.filename,
                "source_sha256": calculate_checksum(pdf_path),
            }
        ),
        encoding="utf-8",
    )

    return path


def test_expected_bronze_filename(
    source: DatasetSource,
) -> None:
    assert get_expected_bronze_files([source]) == {"fuel_price_history_2022.json"}


def test_unsupported_source_format(
    source: DatasetSource,
) -> None:
    invalid = replace(source, format="csv")

    with pytest.raises(
        ValueError,
        match="Unsupported fuel source format",
    ):
        get_expected_bronze_files([invalid])


def test_duplicate_expected_filename(
    source: DatasetSource,
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate expected Bronze filename",
    ):
        get_expected_bronze_files([source, source])


def test_valid_source_coverage(
    bronze_file: Path,
    config_path: Path,
    source: DatasetSource,
) -> None:
    assert validate_source_coverage(
        [bronze_file],
        config_path,
    ) == [source]


def test_missing_registered_dataset(
    config_path: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="Missing registered datasets",
    ):
        validate_source_coverage([], config_path)


def test_unexpected_bronze_dataset(
    bronze_file: Path,
    config_path: Path,
) -> None:
    unexpected = bronze_file.with_name("fuel_price_history_2023.json")

    with pytest.raises(
        ValueError,
        match="Unexpected Bronze datasets",
    ):
        validate_source_coverage(
            [bronze_file, unexpected],
            config_path,
        )


def test_duplicate_bronze_filename(
    bronze_file: Path,
    config_path: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate Bronze filenames",
    ):
        validate_source_coverage(
            [bronze_file, bronze_file],
            config_path,
        )


def test_valid_dataset_metadata(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    validate_dataset_metadata(bronze_file, source)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("dataset_id", "incorrect_dataset"),
        ("year", 2023),
        ("year", "2022"),
        ("year", 2022.0),
        ("source_url", "https://example.com/wrong.pdf"),
        ("source_file", "incorrect.pdf"),
    ],
)
def test_metadata_mismatch(
    bronze_file: Path,
    source: DatasetSource,
    field: str,
    value: object,
) -> None:
    data = json.loads(bronze_file.read_text(encoding="utf-8"))

    data[field] = value

    bronze_file.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match=f"Metadata mismatch.*{field}",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_missing_metadata_field(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    data = json.loads(bronze_file.read_text(encoding="utf-8"))

    del data["dataset_id"]

    bronze_file.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Metadata mismatch.*dataset_id",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_invalid_json(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    bronze_file.write_text(
        "invalid JSON",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Unable to read Bronze dataset",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_json_not_object(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    bronze_file.write_text("[]", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="Expected a JSON object",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_missing_json_file(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    bronze_file.unlink()

    with pytest.raises(
        ValueError,
        match="Unable to read Bronze dataset",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_missing_original_pdf(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    bronze_file.with_suffix(".pdf").unlink()

    with pytest.raises(
        FileNotFoundError,
        match="Original Bronze PDF not found",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_modified_pdf_checksum(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    bronze_file.with_suffix(".pdf").write_bytes(b"%PDF-1.7\nModified content")

    with pytest.raises(
        ValueError,
        match="Source checksum mismatch",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_incorrect_recorded_checksum(
    bronze_file: Path,
    source: DatasetSource,
) -> None:
    data = json.loads(bronze_file.read_text(encoding="utf-8"))

    data["source_sha256"] = "0" * 64

    bronze_file.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Source checksum mismatch",
    ):
        validate_dataset_metadata(bronze_file, source)


def test_combined_source_validation(
    bronze_file: Path,
    config_path: Path,
    source: DatasetSource,
) -> None:
    assert validate_bronze_sources(
        [bronze_file],
        config_path,
    ) == [source]


def test_combined_validation_rejects_modified_pdf(
    bronze_file: Path,
    config_path: Path,
) -> None:
    bronze_file.with_suffix(".pdf").write_bytes(b"Modified source")

    with pytest.raises(
        ValueError,
        match="Source checksum mismatch",
    ):
        validate_bronze_sources(
            [bronze_file],
            config_path,
        )
