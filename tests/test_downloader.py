"""Unit tests for the dataset downloader."""

import hashlib
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

import pytest
import requests
from requests.adapters import HTTPAdapter

from za_fuel_pipeline.extract.downloader import (
    calculate_checksum,
    create_session,
    download_file,
    save_metadata,
    validate_pdf,
)

TEST_URL = "https://example.com/fuel_prices.pdf"
PDF_CONTENT = b"%PDF-1.7\nTest PDF content"


def test_create_session() -> None:
    """Verify that the HTTP session has retry settings."""

    with create_session() as session:
        adapter = session.get_adapter("https://")

        assert isinstance(adapter, HTTPAdapter)

        assert adapter.max_retries.total == 3
        assert 429 in adapter.max_retries.status_forcelist
        assert 503 in adapter.max_retries.status_forcelist


def test_calculate_checksum(tmp_path: Path) -> None:
    """Verify SHA-256 checksum calculation."""

    file_path = tmp_path / "sample.pdf"
    file_path.write_bytes(PDF_CONTENT)

    expected = hashlib.sha256(PDF_CONTENT).hexdigest()

    assert calculate_checksum(file_path) == expected


def test_validate_valid_pdf(tmp_path: Path) -> None:
    """Accept a file with a valid PDF signature."""

    file_path = tmp_path / "valid.pdf"
    file_path.write_bytes(PDF_CONTENT)

    validate_pdf(file_path)


def test_validate_invalid_pdf(tmp_path: Path) -> None:
    """Reject a file without a PDF signature."""

    file_path = tmp_path / "invalid.pdf"
    file_path.write_bytes(b"<html>Server error</html>")

    with pytest.raises(ValueError, match="Invalid PDF signature"):
        validate_pdf(file_path)


def test_download_existing_file(tmp_path: Path) -> None:
    """Avoid downloading a file that already exists."""

    output_path = tmp_path / "fuel_prices.pdf"
    output_path.write_bytes(PDF_CONTENT)

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        metadata = download_file(TEST_URL, output_path)

        mock_session.assert_not_called()

    assert metadata["downloaded"] is False
    assert metadata["filename"] == output_path.name
    assert metadata["file_size_bytes"] == len(PDF_CONTENT)
    assert metadata["sha256"] == hashlib.sha256(PDF_CONTENT).hexdigest()


def test_download_new_file(tmp_path: Path) -> None:
    """Download a new file and generate its metadata."""

    output_path = tmp_path / "fuel_prices.pdf"

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [PDF_CONTENT]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        metadata = download_file(TEST_URL, output_path)

    assert output_path.is_file()
    assert output_path.read_bytes() == PDF_CONTENT
    assert metadata["downloaded"] is True
    assert metadata["source_url"] == TEST_URL
    assert metadata["file_size_bytes"] == len(PDF_CONTENT)

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_force_download(tmp_path: Path) -> None:
    """Replace an existing file when force is enabled."""

    output_path = tmp_path / "fuel_prices.pdf"
    output_path.write_bytes(b"%PDF-1.7\nOld content")

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [PDF_CONTENT]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        metadata = download_file(
            TEST_URL,
            output_path,
            force=True,
        )

    assert metadata["downloaded"] is True
    assert output_path.read_bytes() == PDF_CONTENT


def test_download_http_error(tmp_path: Path) -> None:
    """Handle HTTP errors without leaving partial files."""

    output_path = tmp_path / "fuel_prices.pdf"

    mock_response = MagicMock()
    mock_response.raise_for_status.side_effect = requests.HTTPError(
        "503 Service Unavailable"
    )

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(requests.HTTPError):
            download_file(TEST_URL, output_path)

    assert not output_path.exists()

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_download_empty_file(tmp_path: Path) -> None:
    """Reject an empty downloaded file."""

    output_path = tmp_path / "fuel_prices.pdf"

    mock_response = MagicMock()
    mock_response.iter_content.return_value = []

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(ValueError, match="file is empty"):
            download_file(TEST_URL, output_path)

    assert not output_path.exists()

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_invalid_download_preserves_existing_file(
    tmp_path: Path,
) -> None:
    """Protect an existing file from an invalid replacement."""

    output_path = tmp_path / "fuel_prices.pdf"
    output_path.write_bytes(PDF_CONTENT)

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [b"<html>Server error</html>"]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(
            ValueError,
            match="Invalid PDF signature",
        ):
            download_file(
                TEST_URL,
                output_path,
                force=True,
            )

    assert output_path.read_bytes() == PDF_CONTENT

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_save_metadata(tmp_path: Path) -> None:
    """Save download metadata as a JSON file."""

    output_path = tmp_path / "fuel_prices.pdf"

    metadata = {
        "source_url": TEST_URL,
        "filename": output_path.name,
        "file_size_bytes": len(PDF_CONTENT),
        "downloaded": True,
    }

    save_metadata(metadata, output_path)

    metadata_path = output_path.with_name(output_path.name + ".metadata.json")

    assert metadata_path.is_file()

    saved_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    assert saved_metadata == metadata


ZIP_TEST_URL = "https://example.com/cpi_history.zip"


@pytest.fixture
def zip_content() -> bytes:
    """Create a valid ZIP archive in memory."""

    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "cpi_data.csv",
            "year,month,index\n2025,1,101.2",
        )

    return buffer.getvalue()


def test_download_existing_zip(
    tmp_path: Path,
    zip_content: bytes,
) -> None:
    """Reuse and validate an existing ZIP archive."""

    output_path = tmp_path / "cpi_history.zip"
    output_path.write_bytes(zip_content)

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        metadata = download_file(ZIP_TEST_URL, output_path)

        mock_session.assert_not_called()

    assert metadata["downloaded"] is False
    assert metadata["filename"] == output_path.name
    assert metadata["file_size_bytes"] == len(zip_content)
    assert metadata["sha256"] == hashlib.sha256(zip_content).hexdigest()


def test_download_new_zip(
    tmp_path: Path,
    zip_content: bytes,
) -> None:
    """Download and validate a new ZIP archive."""

    output_path = tmp_path / "cpi_history.zip"

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [zip_content]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        metadata = download_file(ZIP_TEST_URL, output_path)

    assert output_path.read_bytes() == zip_content
    assert metadata["downloaded"] is True
    assert metadata["source_url"] == ZIP_TEST_URL
    assert metadata["file_size_bytes"] == len(zip_content)

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_invalid_existing_zip(tmp_path: Path) -> None:
    """Reject an invalid locally stored ZIP archive."""

    output_path = tmp_path / "cpi_history.zip"
    output_path.write_bytes(b"Invalid ZIP archive")

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        with pytest.raises(
            ValueError,
            match="Invalid ZIP archive",
        ):
            download_file(ZIP_TEST_URL, output_path)

        mock_session.assert_not_called()


def test_download_invalid_zip(tmp_path: Path) -> None:
    """Reject an invalid ZIP response."""

    output_path = tmp_path / "cpi_history.zip"

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [b"Invalid archive content"]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(
            ValueError,
            match="Invalid ZIP archive",
        ):
            download_file(ZIP_TEST_URL, output_path)

    assert not output_path.exists()

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_download_zip_html_response(tmp_path: Path) -> None:
    """Reject an HTML security response returned as HTTP 200."""

    output_path = tmp_path / "cpi_history.zip"

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.iter_content.return_value = [
        b'<html><head><script src="/_Incapsula_Resource"></script></head></html>'
    ]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(
            ValueError,
            match="Invalid ZIP archive",
        ):
            download_file(ZIP_TEST_URL, output_path)

    assert not output_path.exists()

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_invalid_zip_preserves_existing_file(
    tmp_path: Path,
    zip_content: bytes,
) -> None:
    """Preserve a valid archive when replacement fails."""

    output_path = tmp_path / "cpi_history.zip"
    output_path.write_bytes(zip_content)

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [b"<html>Request unsuccessful.</html>"]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        with pytest.raises(
            ValueError,
            match="Invalid ZIP archive",
        ):
            download_file(
                ZIP_TEST_URL,
                output_path,
                force=True,
            )

    assert output_path.read_bytes() == zip_content

    assert not output_path.with_name(output_path.name + ".part").exists()


def test_force_download_valid_zip(
    tmp_path: Path,
    zip_content: bytes,
) -> None:
    """Replace an existing archive with a valid new archive."""

    output_path = tmp_path / "cpi_history.zip"

    with ZipFile(output_path, "w") as archive:
        archive.writestr("old_data.csv", "old content")

    mock_response = MagicMock()
    mock_response.iter_content.return_value = [zip_content]

    with patch("za_fuel_pipeline.extract.downloader.create_session") as mock_session:
        session = mock_session.return_value.__enter__.return_value

        session.get.return_value.__enter__.return_value = mock_response

        metadata = download_file(
            ZIP_TEST_URL,
            output_path,
            force=True,
        )

    assert metadata["downloaded"] is True
    assert output_path.read_bytes() == zip_content

    assert not output_path.with_name(output_path.name + ".part").exists()
