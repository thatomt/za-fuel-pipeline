import json
import sys
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from za_fuel_pipeline.extract.cpi_excel import (
    METADATA_HEADERS,
    WORKSHEET_NAME,
    extract_cpi_excel,
)
from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.extract.source_registry import load_sources
from za_fuel_pipeline.pipeline.cpi_bronze import (
    CpiBronzeResult,
    main,
    process_cpi_dataset,
    run_cpi_bronze_pipeline,
)

DATASET_ID = "cpi_history_202611"
ARCHIVE_NAME = "cpi_history_202611.zip"
SOURCE_URL = "https://example.com/cpi_history.zip"

SESSION_TARGET = "za_fuel_pipeline.extract.downloader.create_session"

INGEST_TARGET = "za_fuel_pipeline.pipeline.cpi_bronze.ingest_cpi_sources"

EXTRACT_TARGET = "za_fuel_pipeline.pipeline.cpi_bronze.extract_cpi_excel"

PERIOD_HEADERS = (
    "MO112024",
    "MO122024",
    "MO012025",
)


def create_cpi_archive(
    path: Path,
    headline_values: tuple[float, ...] = (99.5, 100.0, 100.8),
    sheet_name: str = WORKSHEET_NAME,
) -> Path:
    """Create a realistic CPI ZIP archive for integration tests."""

    path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active

    assert sheet is not None

    sheet.title = sheet_name

    sheet.append(list(METADATA_HEADERS + PERIOD_HEADERS))

    headline_metadata = (
        "P0141",
        "Consumer Price Index",
        "CPS00000",
        "CPI Headline",
        "",
        None,
        "All urban areas",
        "Index",
        "Dec 2024 = 100",
        "2008 01",
        "monthly",
    )

    duplicate_metadata = (
        "P0141",
        "Consumer Price Index",
        "CPS00000",
        "All Items",
        "",
        None,
        "All urban areas",
        "Index",
        "Dec 2024 = 100",
        "2008 01",
        "monthly",
    )

    food_metadata = (
        "P0141",
        "Consumer Price Index",
        "CPS01000",
        "Food and non alcoholic beverages",
        "",
        None,
        "All urban areas",
        "Index",
        "Dec 2024 = 100",
        "2008 01",
        "monthly",
    )

    sheet.append(list(headline_metadata + headline_values))

    sheet.append(list(duplicate_metadata + headline_values))

    sheet.append(list(food_metadata + (98.5, 100.0, None)))

    buffer = BytesIO()

    workbook.save(buffer)
    workbook.close()

    with ZipFile(path, "w") as archive:
        archive.writestr(
            "cpi_history.xlsx",
            buffer.getvalue(),
        )

    return path


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    """Create a temporary CPI source registry."""

    path = tmp_path / "sources.json"

    config = {
        "inflation": {
            "provider": "Statistics South Africa",
            "abbreviation": "Stats SA",
            "country": "South Africa",
            "frequency": "monthly",
            "datasets": [
                {
                    "id": DATASET_ID,
                    "year": 2026,
                    "url": SOURCE_URL,
                    "filename": ARCHIVE_NAME,
                    "format": "zip",
                }
            ],
        }
    }

    path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def bronze_dir(tmp_path: Path) -> Path:
    """Return an isolated Bronze directory."""

    path = tmp_path / "bronze" / "inflation"

    path.mkdir(parents=True)

    return path


@pytest.fixture
def archive_path(bronze_dir: Path) -> Path:
    """Create the registered local CPI archive."""

    return create_cpi_archive(bronze_dir / ARCHIVE_NAME)


@pytest.fixture
def pipeline_result(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> CpiBronzeResult:
    """Execute the complete local Bronze pipeline."""

    assert archive_path.is_file()

    return run_cpi_bronze_pipeline(
        config_path=config_path,
        bronze_dir=bronze_dir,
        local_only=True,
    )


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object."""

    data = json.loads(path.read_text(encoding="utf-8"))

    assert isinstance(data, dict)

    return data


def test_successful_pipeline(
    pipeline_result: CpiBronzeResult,
) -> None:
    assert pipeline_result.source_count == 1
    assert pipeline_result.duration_seconds >= 0

    dataset = pipeline_result.datasets[0]

    assert dataset.dataset_id == DATASET_ID
    assert dataset.archive_path.is_file()
    assert dataset.output_path.is_file()


def test_pipeline_observation_counts(
    pipeline_result: CpiBronzeResult,
) -> None:
    assert pipeline_result.total_observations == 9
    assert pipeline_result.populated_observations == 8
    assert pipeline_result.missing_observations == 1

    assert pipeline_result.completeness == pytest.approx(88.8888888889)


def test_pipeline_dataset_summary(
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    assert dataset.total_series == 3
    assert dataset.unique_series_ids == 2
    assert dataset.total_periods == 3
    assert dataset.first_period == "2024-11-01"
    assert dataset.last_period == "2025-01-01"


def test_pipeline_source_lineage(
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]
    data = read_json(dataset.output_path)

    assert data["dataset_id"] == DATASET_ID
    assert data["year"] == 2026
    assert data["source_group"] == "inflation"
    assert data["source_url"] == SOURCE_URL
    assert data["source_file"] == ARCHIVE_NAME

    assert data["source_sha256"] == calculate_checksum(dataset.archive_path)

    assert data["source_file_size_bytes"] == (dataset.archive_path.stat().st_size)

    assert data["acquisition_method"] == "local_reuse"


def test_pipeline_metadata_created(
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    metadata_path = dataset.archive_path.with_name(
        dataset.archive_path.name + ".metadata.json"
    )

    assert metadata_path.is_file()

    metadata = read_json(metadata_path)

    assert metadata["dataset_id"] == DATASET_ID
    assert metadata["validation_status"] == "passed"
    assert metadata["checksum_algorithm"] == "SHA-256"
    assert metadata["sha256"] == dataset.source_sha256


def test_pipeline_preserves_duplicate_series(
    pipeline_result: CpiBronzeResult,
) -> None:
    data = read_json(pipeline_result.datasets[0].output_path)

    assert data["duplicate_series_ids"] == {"CPS00000": 2}

    assert len(data["series"]) == 3

    first, second = data["series"][:2]

    assert first["source_row"] == 2
    assert second["source_row"] == 3

    assert first["observations"] == second["observations"]

    assert first["metadata"]["H04"] == "CPI Headline"
    assert second["metadata"]["H04"] == "All Items"


def test_pipeline_preserves_missing_observations(
    pipeline_result: CpiBronzeResult,
) -> None:
    data = read_json(pipeline_result.datasets[0].output_path)

    food_series = data["series"][2]

    assert food_series["metadata"]["H03"] == "CPS01000"
    assert food_series["observations"] == [
        98.5,
        100,
        None,
    ]


def test_local_pipeline_avoids_network(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    assert archive_path.is_file()

    with patch(SESSION_TARGET) as mock_session:
        result = run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
            local_only=True,
        )

    mock_session.assert_not_called()

    assert result.source_count == 1


def test_default_pipeline_reuses_archive(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    assert archive_path.is_file()

    with patch(SESSION_TARGET) as mock_session:
        result = run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
        )

    mock_session.assert_not_called()

    assert result.source_count == 1


def test_pipeline_preserves_original_archive(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    original_checksum = calculate_checksum(archive_path)

    run_cpi_bronze_pipeline(
        config_path=config_path,
        bronze_dir=bronze_dir,
        local_only=True,
    )

    assert calculate_checksum(archive_path) == original_checksum


def test_repeated_pipeline_execution(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    first_dataset = pipeline_result.datasets[0]

    original_output = first_dataset.output_path.read_bytes()

    second_result = run_cpi_bronze_pipeline(
        config_path=config_path,
        bronze_dir=bronze_dir,
        local_only=True,
    )

    second_dataset = second_result.datasets[0]

    assert second_dataset.source_sha256 == (first_dataset.source_sha256)

    assert second_dataset.output_path.read_bytes() == (original_output)


def test_multiple_registered_datasets(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    assert archive_path.is_file()

    config = read_json(config_path)

    config["inflation"]["datasets"].append(
        {
            "id": "cpi_history_second",
            "year": 2026,
            "url": "https://example.com/second.zip",
            "filename": "cpi_history_second.zip",
            "format": "zip",
        }
    )

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    create_cpi_archive(bronze_dir / "cpi_history_second.zip")

    result = run_cpi_bronze_pipeline(
        config_path=config_path,
        bronze_dir=bronze_dir,
        local_only=True,
    )

    assert result.source_count == 2
    assert result.total_observations == 18
    assert result.populated_observations == 16
    assert result.missing_observations == 2

    assert all(dataset.output_path.is_file() for dataset in result.datasets)


def test_conflicting_acquisition_modes(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="mutually exclusive",
    ):
        run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
            force=True,
            local_only=True,
        )


def test_missing_local_archive(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    with patch(SESSION_TARGET) as mock_session:
        with pytest.raises(
            FileNotFoundError,
            match="Local CPI archive not found",
        ):
            run_cpi_bronze_pipeline(
                config_path=config_path,
                bronze_dir=bronze_dir,
                local_only=True,
            )

    mock_session.assert_not_called()


def test_missing_configuration(
    tmp_path: Path,
    bronze_dir: Path,
) -> None:
    with pytest.raises(FileNotFoundError):
        run_cpi_bronze_pipeline(
            config_path=tmp_path / "missing.json",
            bronze_dir=bronze_dir,
            local_only=True,
        )


def test_unsupported_source_format(
    config_path: Path,
    bronze_dir: Path,
) -> None:
    config = read_json(config_path)

    source = config["inflation"]["datasets"][0]

    source["format"] = "pdf"
    source["filename"] = "cpi.pdf"

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported CPI source format",
    ):
        run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
        )


def test_orphaned_acquisition_metadata(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    dataset.archive_path.unlink()

    with pytest.raises(
        FileNotFoundError,
        match="metadata exists without its archive",
    ):
        run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
        )


def test_modified_archive_rejected(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    original_output = dataset.output_path.read_bytes()

    metadata_path = dataset.archive_path.with_name(
        dataset.archive_path.name + ".metadata.json"
    )

    original_metadata = metadata_path.read_bytes()

    create_cpi_archive(
        dataset.archive_path,
        headline_values=(90.0, 100.0, 110.0),
    )

    with patch(INGEST_TARGET) as mock_ingest:
        with pytest.raises(ValueError):
            run_cpi_bronze_pipeline(
                config_path=config_path,
                bronze_dir=bronze_dir,
                local_only=True,
            )

    mock_ingest.assert_not_called()

    assert dataset.output_path.read_bytes() == original_output
    assert metadata_path.read_bytes() == original_metadata


def test_invalid_metadata_preserves_output(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    original_output = dataset.output_path.read_bytes()

    metadata_path = dataset.archive_path.with_name(
        dataset.archive_path.name + ".metadata.json"
    )

    metadata = read_json(metadata_path)

    metadata["dataset_id"] = "incorrect_dataset"

    metadata_path.write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
            local_only=True,
        )

    assert dataset.output_path.read_bytes() == original_output


def test_corrupted_archive_rejected(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    archive_path.write_bytes(b"<html>Invalid archive</html>")

    with pytest.raises(ValueError):
        run_cpi_bronze_pipeline(
            config_path=config_path,
            bronze_dir=bronze_dir,
            local_only=True,
        )

    assert not archive_path.with_suffix(".json").exists()


def test_acquisition_count_mismatch(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
) -> None:
    assert archive_path.is_file()

    with patch(
        INGEST_TARGET,
        return_value=0,
    ):
        with pytest.raises(
            ValueError,
            match="acquisition count mismatch",
        ):
            run_cpi_bronze_pipeline(
                config_path=config_path,
                bronze_dir=bronze_dir,
                local_only=True,
            )


def test_extraction_checksum_mismatch(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    original_output = dataset.output_path.read_bytes()

    sources = load_sources(
        config_path,
        "inflation",
    )

    data = extract_cpi_excel(dataset.archive_path)

    data["source_sha256"] = "0" * 64

    with patch(
        EXTRACT_TARGET,
        return_value=data,
    ):
        with pytest.raises(
            ValueError,
            match="extraction checksum mismatch",
        ):
            process_cpi_dataset(
                sources[0],
                bronze_dir,
            )

    assert dataset.output_path.read_bytes() == original_output


def test_extraction_filename_mismatch(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    sources = load_sources(
        config_path,
        "inflation",
    )

    data = extract_cpi_excel(dataset.archive_path)

    data["source_file"] = "incorrect.zip"

    with patch(
        EXTRACT_TARGET,
        return_value=data,
    ):
        with pytest.raises(
            ValueError,
            match="extraction filename mismatch",
        ):
            process_cpi_dataset(
                sources[0],
                bronze_dir,
            )


def test_extraction_failure_preserves_output(
    config_path: Path,
    bronze_dir: Path,
    pipeline_result: CpiBronzeResult,
) -> None:
    dataset = pipeline_result.datasets[0]

    original_output = dataset.output_path.read_bytes()

    with patch(
        EXTRACT_TARGET,
        side_effect=ValueError("Workbook extraction failed"),
    ):
        with pytest.raises(
            ValueError,
            match="Workbook extraction failed",
        ):
            run_cpi_bronze_pipeline(
                config_path=config_path,
                bronze_dir=bronze_dir,
                local_only=True,
            )

    assert dataset.output_path.read_bytes() == original_output


def test_empty_result_properties() -> None:
    result = CpiBronzeResult(
        datasets=(),
        duration_seconds=0.0,
    )

    assert result.source_count == 0
    assert result.total_observations == 0
    assert result.populated_observations == 0
    assert result.missing_observations == 0
    assert result.completeness == 0.0


def test_cli_help(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["cpi_bronze", "--help"],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 0

    output = capsys.readouterr().out

    assert "--local-only" in output
    assert "--force" in output
    assert "--config" in output
    assert "--bronze-dir" in output


def test_cli_success(
    config_path: Path,
    bronze_dir: Path,
    archive_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert archive_path.is_file()

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cpi_bronze",
            "--config",
            str(config_path),
            "--bronze-dir",
            str(bronze_dir),
            "--local-only",
        ],
    )

    assert main() == 0

    output = capsys.readouterr().out

    assert "CPI BRONZE PIPELINE SUMMARY" in output
    assert "Datasets processed: 1" in output
    assert "Total observations: 9" in output
    assert "Populated observations: 8" in output
    assert "Missing observations: 1" in output
    assert "COMPLETED SUCCESSFULLY" in output


def test_cli_failure(
    config_path: Path,
    bronze_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cpi_bronze",
            "--config",
            str(config_path),
            "--bronze-dir",
            str(bronze_dir),
            "--local-only",
        ],
    )

    assert main() == 1


def test_cli_conflicting_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cpi_bronze",
            "--force",
            "--local-only",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2
