import json
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

import pytest

from za_fuel_pipeline.extract.cpi_ingest import (
    ingest_cpi_sources,
    main,
)
from za_fuel_pipeline.extract.downloader import calculate_checksum

DATASET_ID = "cpi_history_202611"
FILENAME = "cpi_history_202611.zip"
SOURCE_URL = "https://example.com/cpi_history.zip"

SESSION_TARGET = "za_fuel_pipeline.extract.downloader.create_session"

DOWNLOAD_TARGET = "za_fuel_pipeline.extract.cpi_ingest.download_file"


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    """Create a temporary CPI source registry."""

    config = {
        "inflation": {
            "provider": "Statistics South Africa",
            "datasets": [
                {
                    "id": DATASET_ID,
                    "year": 2026,
                    "url": SOURCE_URL,
                    "filename": FILENAME,
                    "format": "zip",
                }
            ],
        }
    }

    path = tmp_path / "sources.json"

    path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def bronze_dir(tmp_path: Path) -> Path:
    """Create a temporary inflation Bronze directory."""

    directory = tmp_path / "bronze" / "inflation"
    directory.mkdir(parents=True)

    return directory


@pytest.fixture
def zip_content() -> bytes:
    """Generate a valid synthetic ZIP archive."""

    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "cpi_data.csv",
            "year,month,index\n2025,1,101.2",
        )

    return buffer.getvalue()


@pytest.fixture
def local_archive(
    bronze_dir: Path,
    zip_content: bytes,
) -> Path:
    """Create an existing local CPI archive."""

    path = bronze_dir / FILENAME
    path.write_bytes(zip_content)

    return path


def read_metadata(archive_path: Path) -> dict[str, Any]:
    """Read metadata associated with an archive."""

    metadata_path = archive_path.with_name(archive_path.name + ".metadata.json")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

    assert isinstance(metadata, dict)

    return metadata


def configure_response(
    mock_session: MagicMock,
    content: bytes,
) -> MagicMock:
    """Configure a simulated HTTP download."""

    session = mock_session.return_value.__enter__.return_value

    assert isinstance(session, MagicMock)

    response = MagicMock()
    response.iter_content.return_value = [content]

    session.get.return_value.__enter__.return_value = response

    return session


# Local acquisition tests


def test_local_acquisition(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Acquire an existing archive without network access."""

    with patch(SESSION_TARGET) as mock_session:
        completed = ingest_cpi_sources(
            config_path,
            bronze_dir,
            local_only=True,
        )

    assert completed == 1
    assert local_archive.is_file()

    mock_session.assert_not_called()


def test_local_acquisition_metadata(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Verify persistent acquisition metadata."""

    ingest_cpi_sources(
        config_path,
        bronze_dir,
        local_only=True,
    )

    metadata = read_metadata(local_archive)

    assert metadata["dataset_id"] == DATASET_ID
    assert metadata["year"] == 2026
    assert metadata["source_group"] == "inflation"
    assert metadata["source_url"] == SOURCE_URL
    assert metadata["filename"] == FILENAME
    assert metadata["format"] == "zip"
    assert metadata["downloaded"] is False
    assert metadata["acquisition_method"] == "local_reuse"
    assert metadata["validation_status"] == "passed"
    assert metadata["checksum_algorithm"] == "SHA-256"
    assert metadata["file_size_bytes"] == (local_archive.stat().st_size)
    assert metadata["processed_at"]


def test_local_checksum_preserved(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Ensure acquisition does not modify the original archive."""

    before = calculate_checksum(local_archive)

    ingest_cpi_sources(
        config_path,
        bronze_dir,
        local_only=True,
    )

    after = calculate_checksum(local_archive)

    metadata = read_metadata(local_archive)

    assert before == after
    assert metadata["sha256"] == before


def test_default_mode_reuses_archive(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Reuse an existing archive in default mode."""

    with patch(SESSION_TARGET) as mock_session:
        completed = ingest_cpi_sources(
            config_path,
            bronze_dir,
        )

    assert completed == 1
    assert read_metadata(local_archive)["downloaded"] is False

    mock_session.assert_not_called()


def test_repeated_acquisition(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Repeat acquisition without duplicating source files."""

    checksum = calculate_checksum(local_archive)

    with patch(SESSION_TARGET) as mock_session:
        first = ingest_cpi_sources(
            config_path,
            bronze_dir,
            local_only=True,
        )

        second = ingest_cpi_sources(
            config_path,
            bronze_dir,
            local_only=True,
        )

    assert first == second == 1
    assert calculate_checksum(local_archive) == checksum
    assert len(list(bronze_dir.iterdir())) == 2

    mock_session.assert_not_called()


# Remote acquisition tests


def test_remote_acquisition(
    config_path: Path,
    bronze_dir: Path,
    zip_content: bytes,
) -> None:
    """Download a missing CPI archive."""

    with patch(SESSION_TARGET) as mock_session:
        session = configure_response(
            mock_session,
            zip_content,
        )

        completed = ingest_cpi_sources(
            config_path,
            bronze_dir,
        )

    archive_path = bronze_dir / FILENAME

    assert completed == 1
    assert archive_path.read_bytes() == zip_content

    metadata = read_metadata(archive_path)

    assert metadata["downloaded"] is True
    assert metadata["acquisition_method"] == "remote_download"
    assert metadata["sha256"] == calculate_checksum(archive_path)

    session.get.assert_called_once_with(
        SOURCE_URL,
        stream=True,
        timeout=(10, 60),
    )


def test_force_download(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
) -> None:
    """Replace an existing archive when force is enabled."""

    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "updated.csv",
            "year,month,index\n2025,2,102.5",
        )

    updated_content = buffer.getvalue()

    original_checksum = calculate_checksum(local_archive)

    with patch(SESSION_TARGET) as mock_session:
        configure_response(
            mock_session,
            updated_content,
        )

        completed = ingest_cpi_sources(
            config_path,
            bronze_dir,
            force=True,
        )

    assert completed == 1
    assert local_archive.read_bytes() == updated_content

    assert calculate_checksum(local_archive) != original_checksum

    metadata = read_metadata(local_archive)

    assert metadata["downloaded"] is True
    assert metadata["acquisition_method"] == "remote_download"


def test_remote_html_response(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject an HTML security response instead of a ZIP."""

    html = b"<html><body>Security challenge</body></html>"

    with patch(SESSION_TARGET) as mock_session:
        configure_response(mock_session, html)

        with pytest.raises(ValueError, match="Invalid ZIP"):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
            )

    assert not list(bronze_dir.iterdir())


# Configuration validation tests


def test_conflicting_acquisition_modes(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject force and local-only mode together."""

    with patch(DOWNLOAD_TARGET) as mock_download:
        with pytest.raises(
            ValueError,
            match="cannot be combined",
        ):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
                force=True,
                local_only=True,
            )

    mock_download.assert_not_called()


def test_unsupported_source_format(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject non-ZIP CPI sources."""

    config = json.loads(config_path.read_text(encoding="utf-8"))

    dataset = config["inflation"]["datasets"][0]

    dataset["format"] = "pdf"
    dataset["filename"] = "cpi_history.pdf"

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    with patch(DOWNLOAD_TARGET) as mock_download:
        with pytest.raises(
            ValueError,
            match="supports ZIP",
        ):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
            )

    mock_download.assert_not_called()


def test_missing_configuration(
    tmp_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject a missing source configuration."""

    with patch(DOWNLOAD_TARGET) as mock_download:
        with pytest.raises(FileNotFoundError):
            ingest_cpi_sources(
                tmp_path / "missing.json",
                bronze_dir,
            )

    mock_download.assert_not_called()


def test_missing_inflation_group(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject a registry without an inflation source group."""

    config_path.write_text(
        json.dumps({"fuel_prices": {"datasets": []}}),
        encoding="utf-8",
    )

    with patch(DOWNLOAD_TARGET) as mock_download:
        with pytest.raises(ValueError):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
            )

    mock_download.assert_not_called()


# Failure handling tests


def test_missing_local_archive(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject a missing archive in local-only mode."""

    with patch(SESSION_TARGET) as mock_session:
        with pytest.raises(
            FileNotFoundError,
            match="Local CPI archive not found",
        ):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
                local_only=True,
            )

    mock_session.assert_not_called()

    assert not list(bronze_dir.iterdir())


def test_corrupted_local_archive(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Reject an invalid existing archive."""

    archive_path = bronze_dir / FILENAME
    archive_path.write_bytes(b"Invalid archive")

    with patch(SESSION_TARGET) as mock_session:
        with pytest.raises(ValueError, match="Invalid ZIP"):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
                local_only=True,
            )

    mock_session.assert_not_called()

    assert archive_path.read_bytes() == b"Invalid archive"
    assert not list(bronze_dir.glob("*.metadata.json"))


def test_download_failure(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    """Stop acquisition when downloading fails."""

    with patch(
        DOWNLOAD_TARGET,
        side_effect=RuntimeError("Download failed"),
    ):
        with pytest.raises(
            RuntimeError,
            match="Download failed",
        ):
            ingest_cpi_sources(
                config_path,
                bronze_dir,
            )

    assert not list(bronze_dir.iterdir())


# Command-line interface tests


def test_cli_help(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Display command-line usage."""

    monkeypatch.setattr(
        "sys.argv",
        ["cpi_ingest", "--help"],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 0

    output = capsys.readouterr().out

    assert "--config" in output
    assert "--bronze-dir" in output
    assert "--force" in output
    assert "--local-only" in output


def test_cli_success(
    config_path: Path,
    bronze_dir: Path,
    local_archive: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Run successful local acquisition through the CLI."""

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_ingest",
            "--config",
            str(config_path),
            "--bronze-dir",
            str(bronze_dir),
            "--local-only",
        ],
    )

    assert main() == 0

    output = capsys.readouterr().out

    assert "CPI datasets successfully acquired: 1" in output
    assert read_metadata(local_archive)["downloaded"] is False


def test_cli_missing_archive(
    config_path: Path,
    bronze_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return a failure code for a missing local archive."""

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_ingest",
            "--config",
            str(config_path),
            "--bronze-dir",
            str(bronze_dir),
            "--local-only",
        ],
    )

    with patch(SESSION_TARGET) as mock_session:
        assert main() == 1

    mock_session.assert_not_called()


def test_cli_conflicting_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject mutually exclusive command-line options."""

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_ingest",
            "--force",
            "--local-only",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2


def test_cli_force_option(
    config_path: Path,
    bronze_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forward the force option to the acquisition function."""

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_ingest",
            "--config",
            str(config_path),
            "--bronze-dir",
            str(bronze_dir),
            "--force",
        ],
    )

    with patch(
        "za_fuel_pipeline.extract.cpi_ingest.ingest_cpi_sources",
        return_value=1,
    ) as mock_ingest:
        assert main() == 0

    mock_ingest.assert_called_once_with(
        config_path=config_path,
        bronze_dir=bronze_dir,
        force=True,
        local_only=False,
    )
