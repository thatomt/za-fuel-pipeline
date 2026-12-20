"""Tests for configuration-driven dataset ingestion."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from za_fuel_pipeline.extract.ingest import ingest_sources


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    """Create a temporary source registry."""

    path = tmp_path / "sources.json"

    config = {
        "fuel_prices": {
            "datasets": [
                {
                    "id": "fuel_price_history_2022",
                    "year": 2022,
                    "url": "https://example.com/fuel_prices.pdf",
                    "filename": "fuel_price_history_2022.pdf",
                    "format": "pdf",
                }
            ]
        }
    }

    path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    return path


def test_ingest_sources(
    tmp_path: Path,
    config_path: Path,
) -> None:
    """Verify ingestion and data lineage."""

    bronze_dir = tmp_path / "bronze"

    download_metadata = {
        "source_url": "https://example.com/fuel_prices.pdf",
        "filename": "fuel_price_history_2022.pdf",
        "sha256": "a" * 64,
        "file_size_bytes": 100,
        "downloaded": True,
    }

    extracted_data = {
        "source": "DMPR",
        "source_file": "fuel_price_history_2022.pdf",
        "total_pages": 1,
        "total_tables": 1,
        "tables": [],
    }

    with (
        patch(
            "za_fuel_pipeline.extract.ingest.download_file",
            return_value=download_metadata,
        ) as mock_download,
        patch(
            "za_fuel_pipeline.extract.ingest.extract_fuel_pdf",
            return_value=extracted_data,
        ) as mock_extract,
    ):
        completed = ingest_sources(
            config_path=config_path,
            bronze_dir=bronze_dir,
        )

    assert completed == 1

    pdf_path = bronze_dir / "fuel_price_history_2022.pdf"

    mock_download.assert_called_once_with(
        "https://example.com/fuel_prices.pdf",
        pdf_path,
        force=False,
    )

    mock_extract.assert_called_once_with(pdf_path)

    json_path = bronze_dir / "fuel_price_history_2022.json"
    metadata_path = bronze_dir / ("fuel_price_history_2022.pdf.metadata.json")

    assert json_path.is_file()
    assert metadata_path.is_file()

    data = json.loads(json_path.read_text(encoding="utf-8"))

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    assert data["dataset_id"] == "fuel_price_history_2022"
    assert data["year"] == 2022
    assert data["source"] == "DMPR"
    assert data["source_sha256"] == metadata["sha256"]
    assert data["source_url"] == metadata["source_url"]
    assert metadata["source_group"] == "fuel_prices"


def test_ingest_force_download(
    tmp_path: Path,
    config_path: Path,
) -> None:
    """Pass the force option to the downloader."""

    bronze_dir = tmp_path / "bronze"

    with (
        patch(
            "za_fuel_pipeline.extract.ingest.download_file",
            return_value={"sha256": "a" * 64},
        ) as mock_download,
        patch(
            "za_fuel_pipeline.extract.ingest.extract_fuel_pdf",
            return_value={"tables": []},
        ),
    ):
        completed = ingest_sources(
            config_path=config_path,
            bronze_dir=bronze_dir,
            force=True,
        )

    assert completed == 1

    mock_download.assert_called_once_with(
        "https://example.com/fuel_prices.pdf",
        bronze_dir / "fuel_price_history_2022.pdf",
        force=True,
    )


def test_ingest_unsupported_format(
    tmp_path: Path,
    config_path: Path,
) -> None:
    """Reject formats not yet supported by fuel ingestion."""

    config = json.loads(config_path.read_text(encoding="utf-8"))

    dataset = config["fuel_prices"]["datasets"][0]

    dataset["format"] = "csv"
    dataset["filename"] = "fuel_prices.csv"

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    with patch("za_fuel_pipeline.extract.ingest.download_file") as mock_download:
        with pytest.raises(ValueError, match="supports PDF"):
            ingest_sources(
                config_path=config_path,
                bronze_dir=tmp_path / "bronze",
            )

        mock_download.assert_not_called()


def test_ingest_download_failure(
    tmp_path: Path,
    config_path: Path,
) -> None:
    """Stop ingestion when downloading fails."""

    bronze_dir = tmp_path / "bronze"

    with (
        patch(
            "za_fuel_pipeline.extract.ingest.download_file",
            side_effect=RuntimeError("Download failed"),
        ),
        patch("za_fuel_pipeline.extract.ingest.extract_fuel_pdf") as mock_extract,
    ):
        with pytest.raises(RuntimeError, match="Download failed"):
            ingest_sources(
                config_path=config_path,
                bronze_dir=bronze_dir,
            )

        mock_extract.assert_not_called()

    assert not list(bronze_dir.glob("*.json"))
