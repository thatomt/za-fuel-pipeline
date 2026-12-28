import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

import openpyxl
import pyarrow.parquet as pq
import pytest

from za_fuel_pipeline.extract.cpi_excel import (
    METADATA_HEADERS,
    WORKSHEET_NAME,
)
from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
)
from za_fuel_pipeline.load.cpi_silver_schema import (
    CPI_SILVER_SCHEMA,
)
from za_fuel_pipeline.pipeline.cpi_bronze import (
    run_cpi_bronze_pipeline,
)
from za_fuel_pipeline.pipeline.cpi_silver import (
    OUTPUT_FILENAME,
    CpiSilverResult,
    enforce_validation_gate,
    main,
    resolve_bronze_paths,
    run_cpi_silver_pipeline,
    select_cpi_source,
)
from za_fuel_pipeline.validation.cpi_lineage import (
    CpiLineageIssue,
)
from za_fuel_pipeline.validation.cpi_quality import (
    CpiQualityIssue,
)


@pytest.fixture
def pipeline_config(
    tmp_path: Path,
) -> dict[str, Any]:
    """Create a complete local CPI Bronze test environment."""

    bronze_dir = tmp_path / "bronze"
    silver_dir = tmp_path / "silver"
    config_dir = tmp_path / "config"

    bronze_dir.mkdir()
    config_dir.mkdir()

    source_config = config_dir / "sources.json"
    series_config = config_dir / "cpi_series.json"
    coverage_config = config_dir / "cpi_coverage.json"

    dataset_id = "cpi_history_test"
    filename = f"{dataset_id}.zip"

    source_config.write_text(
        json.dumps(
            {
                "inflation": {
                    "provider": "Statistics South Africa",
                    "abbreviation": "Stats SA",
                    "country": "South Africa",
                    "frequency": "monthly",
                    "datasets": [
                        {
                            "id": dataset_id,
                            "year": 2025,
                            "url": ("https://www.statssa.gov.za/test_cpi.zip"),
                            "filename": filename,
                            "format": "zip",
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )

    registry = json.loads(Path("config/cpi_series.json").read_text(encoding="utf-8"))

    registry["series"] = [
        series
        for series in registry["series"]
        if series["series_id"]
        in {
            "headline_cpi",
            "fuel",
        }
    ]

    assert len(registry["series"]) == 2

    series_config.write_text(
        json.dumps(registry),
        encoding="utf-8",
    )

    coverage_config.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "dataset": "inflation",
                "first_period": "2024-12-01",
                "last_period": "2025-12-01",
                "allow_missing_indices": False,
            }
        ),
        encoding="utf-8",
    )

    workbook = openpyxl.Workbook()

    worksheet = workbook.active
    assert worksheet is not None

    worksheet.title = WORKSHEET_NAME

    periods = [
        "MO122024",
        *[f"MO{month:02d}2025" for month in range(1, 13)],
    ]

    worksheet.append([*METADATA_HEADERS, *periods])

    headline_values = [100 + month for month in range(13)]

    fuel_values = [100 + month * 2 for month in range(13)]

    def append_series(
        source_id: str,
        category: str,
        values: list[int],
    ) -> None:
        worksheet.append(
            [
                "P0141",
                "Consumer Price Index",
                source_id,
                category,
                None,
                None,
                "All urban areas",
                "Index",
                "Dec 2024 = 100",
                "2024 12",
                "monthly",
                *values,
            ]
        )

    append_series(
        "CPS00000",
        "CPI Headline",
        headline_values,
    )

    # Duplicate source identifier with another classification.
    append_series(
        "CPS00000",
        "All Items",
        headline_values,
    )

    append_series(
        "CPS07221",
        "Fuel",
        fuel_values,
    )

    workbook_path = tmp_path / "cpi_test.xlsx"

    workbook.save(workbook_path)
    workbook.close()

    archive_path = bronze_dir / filename

    with ZipFile(archive_path, "w") as archive:
        archive.write(
            workbook_path,
            arcname=workbook_path.name,
        )

    with patch(
        "requests.sessions.Session.request",
        side_effect=AssertionError("Unexpected network request."),
    ):
        bronze_result = run_cpi_bronze_pipeline(
            config_path=source_config,
            bronze_dir=bronze_dir,
            local_only=True,
        )

    assert bronze_result.source_count == 1
    assert bronze_result.total_observations == 39

    return {
        "source_config": source_config,
        "series_config": series_config,
        "coverage_config": coverage_config,
        "bronze_dir": bronze_dir,
        "silver_dir": silver_dir,
    }


@pytest.fixture
def result(
    pipeline_config: dict[str, Any],
) -> CpiSilverResult:
    """Execute the actual CPI Silver pipeline."""

    return run_cpi_silver_pipeline(**pipeline_config)


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object for test assertions."""

    data = json.loads(path.read_text(encoding="utf-8"))

    assert isinstance(data, dict)

    return data


# Source selection


def test_select_single_source(
    pipeline_config: dict[str, Any],
) -> None:
    source = select_cpi_source(pipeline_config["source_config"])

    assert source.id == "cpi_history_test"
    assert source.format == "zip"


def test_select_explicit_source(
    pipeline_config: dict[str, Any],
) -> None:
    source = select_cpi_source(
        pipeline_config["source_config"],
        "cpi_history_test",
    )

    assert source.id == "cpi_history_test"


def test_unknown_source_rejected(
    pipeline_config: dict[str, Any],
) -> None:
    with pytest.raises(
        ValueError,
        match="Unknown CPI dataset ID",
    ):
        select_cpi_source(
            pipeline_config["source_config"],
            "unknown",
        )


def test_multiple_snapshots_require_selection(
    pipeline_config: dict[str, Any],
) -> None:
    config_path = pipeline_config["source_config"]

    data = read_json(config_path)

    datasets = data["inflation"]["datasets"]

    second = datasets[0].copy()

    second.update(
        {
            "id": "cpi_history_second",
            "filename": "cpi_history_second.zip",
        }
    )

    datasets.append(second)

    config_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Multiple CPI snapshots",
    ):
        select_cpi_source(config_path)

    selected = select_cpi_source(
        config_path,
        "cpi_history_second",
    )

    assert selected.id == "cpi_history_second"


def test_non_zip_source_rejected(
    pipeline_config: dict[str, Any],
) -> None:
    config_path = pipeline_config["source_config"]

    data = read_json(config_path)

    source = data["inflation"]["datasets"][0]

    source["format"] = "xlsx"
    source["filename"] = "cpi_history_test.xlsx"

    config_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="requires a registered ZIP source",
    ):
        select_cpi_source(config_path)


# Bronze file discovery


def test_resolve_bronze_paths(
    pipeline_config: dict[str, Any],
) -> None:
    source = select_cpi_source(pipeline_config["source_config"])

    archive, bronze = resolve_bronze_paths(
        source,
        pipeline_config["bronze_dir"],
    )

    assert archive.is_file()
    assert bronze.is_file()

    assert archive.suffix == ".zip"
    assert bronze.suffix == ".json"


def test_missing_bronze_directory(
    tmp_path: Path,
) -> None:
    source = DatasetSource(
        id="test",
        year=2025,
        url="https://example.com/test.zip",
        filename="test.zip",
        format="zip",
    )

    with pytest.raises(
        FileNotFoundError,
        match="CPI Bronze directory not found",
    ):
        resolve_bronze_paths(
            source,
            tmp_path / "missing",
        )


@pytest.mark.parametrize(
    "filename",
    [
        "cpi_history_test.zip",
        "cpi_history_test.json",
        "cpi_history_test.zip.metadata.json",
    ],
)
def test_missing_required_bronze_file(
    pipeline_config: dict[str, Any],
    filename: str,
) -> None:
    source = select_cpi_source(pipeline_config["source_config"])

    bronze_dir = pipeline_config["bronze_dir"]

    (bronze_dir / filename).unlink()

    with pytest.raises(
        FileNotFoundError,
        match="Required CPI Bronze file not found",
    ):
        resolve_bronze_paths(
            source,
            bronze_dir,
        )


# Successful end-to-end execution


def test_complete_pipeline(
    result: CpiSilverResult,
) -> None:
    assert result.dataset_id == "cpi_history_test"

    assert result.total_records == 26
    assert result.validation_passed

    assert result.quality_report.available_indices == 26
    assert result.quality_report.missing_indices == 0

    assert result.quality_report.available_mom_rates == 24
    assert result.quality_report.available_yoy_rates == 2

    assert result.quality_report.error_count == 0
    assert result.quality_report.warning_count == 0

    assert result.coverage_report.coverage_percentage == 100

    assert result.lineage_report.reconciliation_percentage == 100

    assert result.output_path.is_file()
    assert result.validation_report_path.is_file()

    assert result.duration_seconds >= 0


def test_published_parquet_schema(
    result: CpiSilverResult,
) -> None:
    table = pq.read_table(result.output_path)

    assert table.num_rows == 26
    assert table.num_columns == 28

    assert table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    )

    table.validate(full=True)


def test_duplicate_source_classification_resolved(
    result: CpiSilverResult,
) -> None:
    table = pq.read_table(
        result.output_path,
        filters=[("series_id", "=", "headline_cpi")],
    )

    assert table.num_rows == 13

    assert set(table.column("source_category").to_pylist()) == {"CPI Headline"}

    assert set(table.column("source_row").to_pylist()) == {2}


def test_independent_inflation_values(
    result: CpiSilverResult,
) -> None:
    table = pq.read_table(
        result.output_path,
        filters=[
            (
                "observation_date",
                "=",
                date(2025, 12, 1),
            )
        ],
    )

    rows = {row["series_id"]: row for row in table.to_pylist()}

    headline = rows["headline_cpi"]
    fuel = rows["fuel"]

    assert headline["index_value"] == Decimal("112")

    assert headline["mom_inflation_pct"] == Decimal("0.9009")

    assert headline["yoy_inflation_pct"] == Decimal("12.0000")

    assert fuel["index_value"] == Decimal("124")

    assert fuel["mom_inflation_pct"] == Decimal("1.6393")

    assert fuel["yoy_inflation_pct"] == Decimal("24.0000")


def test_expected_initial_rate_nulls(
    result: CpiSilverResult,
) -> None:
    table = pq.read_table(result.output_path)

    assert table.column("index_value").null_count == 0

    assert table.column("mom_inflation_pct").null_count == 2

    assert table.column("yoy_inflation_pct").null_count == 24


def test_validation_report_contents(
    result: CpiSilverResult,
) -> None:
    report = read_json(result.validation_report_path)

    assert report["validation_passed"] is True

    assert report["summary"]["total_records"] == 26

    assert report["data_quality"]["passed"] is True

    assert report["historical_coverage"]["passed"] is True

    assert report["source_lineage"]["passed"] is True

    assert report["source_lineage"]["reconciled_records"] == 26

    assert (
        report["source_lineage"]["source_sha256"] == result.lineage_report.source_sha256
    )


def test_repeat_execution(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = pq.read_table(result.output_path)

    repeated = run_cpi_silver_pipeline(**pipeline_config)

    restored = pq.read_table(repeated.output_path)

    assert original.equals(
        restored,
        check_metadata=True,
    )

    assert result.validation_report_path != repeated.validation_report_path

    assert result.validation_report_path.is_file()
    assert repeated.validation_report_path.is_file()


def test_offline_execution(
    pipeline_config: dict[str, Any],
) -> None:
    with patch(
        "requests.sessions.Session.request",
        side_effect=AssertionError("Unexpected HTTP request."),
    ) as request:
        result = run_cpi_silver_pipeline(**pipeline_config)

    assert result.validation_passed
    assert request.call_count == 0


def test_custom_precision_and_compression(
    pipeline_config: dict[str, Any],
) -> None:
    result = run_cpi_silver_pipeline(
        **pipeline_config,
        decimal_places=6,
        compression="none",
    )

    assert result.decimal_places == 6
    assert result.compression == "none"

    metadata = pq.read_metadata(result.output_path)

    assert metadata.row_group(0).column(0).compression == "UNCOMPRESSED"

    report = read_json(result.validation_report_path)

    assert report["configuration"]["inflation_decimal_places"] == 6


# Validation gate


@pytest.mark.parametrize(
    "failure",
    ["quality", "coverage", "lineage", "all"],
)
def test_validation_gate_rejects_failures(
    result: CpiSilverResult,
    failure: str,
) -> None:
    quality = result.quality_report
    coverage = result.coverage_report
    lineage = result.lineage_report

    if failure in {"quality", "all"}:
        quality = replace(
            quality,
            issues=(
                CpiQualityIssue(
                    rule="test_error",
                    severity="error",
                    message="Synthetic quality failure.",
                ),
            ),
        )

    if failure in {"coverage", "all"}:
        coverage = replace(
            coverage,
            missing_keys=(
                (
                    date(2025, 12, 1),
                    "fuel",
                ),
            ),
        )

    if failure in {"lineage", "all"}:
        lineage = replace(
            lineage,
            reconciled_records=25,
            issues=(
                CpiLineageIssue(
                    rule="test_error",
                    message="Synthetic lineage failure.",
                ),
            ),
        )

    with pytest.raises(
        ValueError,
        match="CPI Silver validation failed",
    ):
        enforce_validation_gate(
            quality,
            coverage,
            lineage,
            result.validation_report_path,
        )


# Failure protection


@pytest.mark.parametrize(
    "overrides",
    [
        {"dataset_id": "unknown"},
        {"compression": "invalid"},
        {"decimal_places": -1},
        {"decimal_places": 11},
    ],
)
def test_invalid_configuration_preserves_output(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
    overrides: dict[str, Any],
) -> None:
    original = result.output_path.read_bytes()

    kwargs = {
        **pipeline_config,
        **overrides,
    }

    with pytest.raises(ValueError):
        run_cpi_silver_pipeline(**kwargs)

    assert result.output_path.read_bytes() == original


def test_failed_coverage_saves_audit_report(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = result.output_path.read_bytes()

    config_path = pipeline_config["coverage_config"]

    config = read_json(config_path)

    config["last_period"] = "2026-01-01"

    config_path.write_text(
        json.dumps(config),
        encoding="utf-8",
    )

    reports_dir = result.validation_report_path.parent

    existing_reports = set(reports_dir.glob("*.json"))

    with pytest.raises(
        ValueError,
        match="historical coverage",
    ):
        run_cpi_silver_pipeline(**pipeline_config)

    new_reports = set(reports_dir.glob("*.json")) - existing_reports

    assert len(new_reports) == 1

    report = read_json(new_reports.pop())

    assert report["validation_passed"] is False

    assert report["historical_coverage"]["passed"] is False

    assert report["historical_coverage"]["missing_key_count"] == 2

    assert result.output_path.read_bytes() == original


def test_modified_bronze_rejected(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = result.output_path.read_bytes()

    data = read_json(result.bronze_path)

    data["series"][0]["observations"][0] = 999

    result.bronze_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="CPI Bronze extraction mismatch",
    ):
        run_cpi_silver_pipeline(**pipeline_config)

    assert result.output_path.read_bytes() == original


def test_modified_archive_rejected(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = result.output_path.read_bytes()

    result.archive_path.write_bytes(b"Invalid ZIP archive.")

    with pytest.raises(ValueError):
        run_cpi_silver_pipeline(**pipeline_config)

    assert result.output_path.read_bytes() == original


def test_report_failure_prevents_publication(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = result.output_path.read_bytes()

    with (
        patch(
            "za_fuel_pipeline.pipeline.cpi_silver.save_cpi_validation_report",
            side_effect=OSError("Audit report write failed."),
        ),
        patch("za_fuel_pipeline.pipeline.cpi_silver.write_cpi_observations") as writer,
    ):
        with pytest.raises(
            OSError,
            match="Audit report write failed",
        ):
            run_cpi_silver_pipeline(**pipeline_config)

        writer.assert_not_called()

    assert result.output_path.read_bytes() == original


def test_missing_persisted_report_rejected(
    pipeline_config: dict[str, Any],
    tmp_path: Path,
) -> None:
    with (
        patch(
            "za_fuel_pipeline.pipeline.cpi_silver.save_cpi_validation_report",
            return_value=tmp_path / "missing.json",
        ),
        patch("za_fuel_pipeline.pipeline.cpi_silver.write_cpi_observations") as writer,
    ):
        with pytest.raises(
            RuntimeError,
            match="validation report was not persisted",
        ):
            run_cpi_silver_pipeline(**pipeline_config)

        writer.assert_not_called()


def test_writer_failure_preserves_existing_output(
    pipeline_config: dict[str, Any],
    result: CpiSilverResult,
) -> None:
    original = result.output_path.read_bytes()

    with patch(
        "za_fuel_pipeline.load.cpi_silver_writer.verify_cpi_parquet_file",
        side_effect=ValueError("Parquet verification failed."),
    ):
        with pytest.raises(
            ValueError,
            match="Parquet verification failed",
        ):
            run_cpi_silver_pipeline(**pipeline_config)

    assert result.output_path.read_bytes() == original

    assert not list(result.output_path.parent.rglob("*.part"))


# Command-line interface


def build_cli_arguments(
    config: dict[str, Any],
) -> list[str]:
    """Construct explicit CLI arguments."""

    return [
        "--source-config",
        str(config["source_config"]),
        "--series-config",
        str(config["series_config"]),
        "--coverage-config",
        str(config["coverage_config"]),
        "--bronze-dir",
        str(config["bronze_dir"]),
        "--silver-dir",
        str(config["silver_dir"]),
    ]


def test_cli_success(
    pipeline_config: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = build_cli_arguments(pipeline_config)

    exit_code = main(args)

    captured = capsys.readouterr()

    assert exit_code == 0

    assert "CPI SILVER PIPELINE COMPLETED SUCCESSFULLY" in captured.out

    assert (pipeline_config["silver_dir"] / OUTPUT_FILENAME).is_file()


def test_cli_failure(
    pipeline_config: dict[str, Any],
) -> None:
    args = build_cli_arguments(pipeline_config)

    args.extend(["--dataset-id", "unknown"])

    assert main(args) == 1


def test_cli_invalid_compression(
    pipeline_config: dict[str, Any],
) -> None:
    args = build_cli_arguments(pipeline_config)

    args.extend(["--compression", "invalid"])

    with pytest.raises(SystemExit) as exc:
        main(args)

    assert exc.value.code == 2


def test_cli_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])

    assert exc.value.code == 0

    output = capsys.readouterr().out

    assert "--source-config" in output
    assert "--series-config" in output
    assert "--coverage-config" in output
    assert "--dataset-id" in output
    assert "--compression" in output
    assert "--decimal-places" in output
