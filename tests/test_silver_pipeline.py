import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest

from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.pipeline.silver import (
    discover_bronze_files,
    load_bronze_records,
    main,
    run_silver_pipeline,
)
from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord


@pytest.fixture
def bronze_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "bronze"
    directory.mkdir()

    pdf_path = directory / "fuel_price_history_2022.pdf"

    pdf_path.write_bytes(b"%PDF-1.7\nSynthetic fuel price test document")

    document = {
        "dataset_id": "fuel_price_history_2022",
        "year": 2022,
        "source_url": "https://example.com/fuel.pdf",
        "source_file": pdf_path.name,
        "source_sha256": calculate_checksum(pdf_path),
    }

    pdf_path.with_suffix(".json").write_text(
        json.dumps(document),
        encoding="utf-8",
    )

    return directory


@pytest.fixture
def source_config(tmp_path: Path) -> Path:
    path = tmp_path / "sources.json"

    path.write_text(
        json.dumps(
            {
                "fuel_prices": {
                    "datasets": [
                        {
                            "id": "fuel_price_history_2022",
                            "year": 2022,
                            "url": "https://example.com/fuel.pdf",
                            "filename": "fuel_price_history_2022.pdf",
                            "format": "pdf",
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def coverage_config(tmp_path: Path) -> Path:
    path = tmp_path / "fuel_coverage.json"

    path.write_text(
        json.dumps(
            {
                "dataset": "fuel_prices",
                "schema_version": "1.0",
                "allowed_missing_months": [
                    {
                        "year": 2022,
                        "month": 12,
                        "reason": "Synthetic November historical report.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def annual_records(
    valid_records: list[FuelPriceRecord],
    bronze_dir: Path,
) -> list[FuelPriceRecord]:
    january_records = [record for record in valid_records if record.month == 1]

    checksum = calculate_checksum(bronze_dir / "fuel_price_history_2022.pdf")

    return [
        replace(
            record,
            price_date=date(2022, month, 1),
            month=month,
            source_sha256=checksum,
        )
        for month in range(1, 13)
        for record in january_records
    ]


def test_discover_bronze_files(
    bronze_dir: Path,
) -> None:
    files = discover_bronze_files(bronze_dir)

    assert len(files) == 1
    assert files[0].name == "fuel_price_history_2022.json"


def test_metadata_files_excluded(
    bronze_dir: Path,
) -> None:
    (bronze_dir / "fuel_price_history_2022.pdf.metadata.json").touch()
    (bronze_dir / "fuel_price_history_2022.pdf").touch()
    (bronze_dir / "unrelated.json").touch()

    files = discover_bronze_files(bronze_dir)

    assert len(files) == 1


def test_discovery_order(
    bronze_dir: Path,
) -> None:
    (bronze_dir / "fuel_price_history_2020.json").touch()
    (bronze_dir / "fuel_price_history_2021.json").touch()

    files = discover_bronze_files(bronze_dir)

    assert files == sorted(files)
    assert len(files) == 3


def test_missing_bronze_directory(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        FileNotFoundError,
        match="Bronze directory not found",
    ):
        discover_bronze_files(tmp_path / "missing")


def test_empty_bronze_directory(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        FileNotFoundError,
        match="No extracted fuel-price datasets",
    ):
        discover_bronze_files(tmp_path)


def test_load_bronze_records(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
) -> None:
    files = discover_bronze_files(bronze_dir)

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ) as mock_transform:
        records = load_bronze_records(files)

    assert records == valid_records
    expected_document = json.loads(files[0].read_text(encoding="utf-8"))

    mock_transform.assert_called_once_with(expected_document)


@pytest.mark.parametrize(
    "content",
    ["invalid JSON", "[]", "null", '"text"'],
)
def test_invalid_bronze_json(
    tmp_path: Path,
    content: str,
) -> None:
    path = tmp_path / "fuel_price_history_2022.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="Failed to transform",
    ):
        load_bronze_records([path])


def test_transformation_failure(
    bronze_dir: Path,
) -> None:
    files = discover_bronze_files(bronze_dir)

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            side_effect=ValueError("Invalid source layout"),
        ),
        pytest.raises(
            ValueError,
            match="Invalid source layout",
        ),
    ):
        load_bronze_records(files)


def test_successful_pipeline(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert result.source_count == 1
    assert result.output_path.is_file()
    assert result.quality_report_path.is_file()
    assert result.quality_report.passed
    assert result.duration_seconds >= 0

    table = pq.read_table(result.output_path)

    assert table.num_rows == 84
    assert table.num_columns == 22


def test_pipeline_preserves_warnings(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    annual_records[-1] = replace(
        annual_records[-1],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert result.quality_report.passed
    assert result.quality_report.warning_count == 1
    assert result.output_path.is_file()


def test_failed_validation_saves_report(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    annual_records[0] = replace(
        annual_records[0],
        price_zar_per_litre=Decimal("-1"),
    )

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=annual_records,
        ),
        pytest.raises(
            ValueError,
            match="Silver pipeline stopped",
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    reports = list((silver_dir / "quality_reports").glob("*.json"))

    assert len(reports) == 1

    document = json.loads(reports[0].read_text(encoding="utf-8"))

    assert document["validation_passed"] is False
    assert document["summary"]["error_count"] > 0
    assert not (silver_dir / "fuel_prices.parquet").exists()


def test_failed_validation_preserves_existing_output(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    original = result.output_path.read_bytes()

    annual_records[0] = replace(
        annual_records[0],
        price_zar_per_litre=Decimal("-1"),
    )

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=annual_records,
        ),
        pytest.raises(
            ValueError,
            match="validation errors",
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert result.output_path.read_bytes() == original


@pytest.mark.parametrize(
    "threshold",
    [
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_threshold(
    bronze_dir: Path,
    tmp_path: Path,
    threshold: Decimal,
) -> None:
    with pytest.raises(
        ValueError,
        match="threshold must be finite and positive",
    ):
        run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
            threshold=threshold,
        )


def test_custom_pipeline_configuration(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
            threshold=Decimal("15"),
            compression="snappy",
            source_config=source_config,
            coverage_config=coverage_config,
        )

    document = json.loads(result.quality_report_path.read_text(encoding="utf-8"))

    assert document["configuration"] == {
        "monthly_change_threshold_percentage": "15",
    }

    metadata = pq.read_metadata(result.output_path)

    assert metadata.row_group(0).column(0).compression == "SNAPPY"


def test_repeated_pipeline_execution(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        first = run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

        second = run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert first.output_path == second.output_path

    assert first.quality_report_path != second.quality_report_path

    assert first.quality_report_path.is_file()
    assert second.quality_report_path.is_file()

    assert pq.read_table(second.output_path).num_rows == 84


def test_cli_success(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "silver",
            "--bronze-dir",
            str(bronze_dir),
            "--silver-dir",
            str(tmp_path / "silver"),
            "--source-config",
            str(source_config),
            "--coverage-config",
            str(coverage_config),
        ],
    )

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        exit_code = main()

    assert exit_code == 0
    assert "Status: SUCCESS" in capsys.readouterr().out


def test_cli_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "silver",
            "--bronze-dir",
            str(tmp_path / "missing"),
        ],
    )

    assert main() == 1


@pytest.mark.parametrize(
    ("failure", "expected_message"),
    [
        (
            "missing_dataset",
            "Missing registered datasets",
        ),
        (
            "unexpected_dataset",
            "Unexpected Bronze datasets",
        ),
        (
            "modified_pdf",
            "Source checksum mismatch",
        ),
        (
            "incorrect_metadata",
            "Metadata mismatch",
        ),
    ],
)
def test_pipeline_rejects_invalid_sources(
    bronze_dir: Path,
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
    failure: str,
    expected_message: str,
) -> None:
    silver_dir = tmp_path / "silver"

    json_path = bronze_dir / "fuel_price_history_2022.json"

    pdf_path = bronze_dir / "fuel_price_history_2022.pdf"

    if failure == "missing_dataset":
        json_path.unlink()

        # Keep another dataset so discovery succeeds
        # and registered coverage validation is reached.
        (bronze_dir / "fuel_price_history_2023.json").write_text("{}", encoding="utf-8")

    elif failure == "unexpected_dataset":
        (bronze_dir / "fuel_price_history_2023.json").write_text("{}", encoding="utf-8")

    elif failure == "modified_pdf":
        pdf_path.write_bytes(b"%PDF-1.7\nModified source content")

    elif failure == "incorrect_metadata":
        document = json.loads(json_path.read_text(encoding="utf-8"))

        document["year"] = 2023

        json_path.write_text(
            json.dumps(document),
            encoding="utf-8",
        )

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices"
        ) as mock_transform,
        pytest.raises(
            ValueError,
            match=expected_message,
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    mock_transform.assert_not_called()

    assert not (silver_dir / "fuel_prices.parquet").exists()


@pytest.mark.parametrize(
    ("failure", "expected_exception", "expected_message"),
    [
        (
            "missing_config",
            FileNotFoundError,
            "fuel_coverage.json",
        ),
        (
            "invalid_config",
            ValueError,
            "Invalid coverage configuration dataset",
        ),
    ],
)
def test_pipeline_rejects_invalid_coverage_config(
    bronze_dir: Path,
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
    failure: str,
    expected_exception: type[Exception],
    expected_message: str,
) -> None:
    silver_dir = tmp_path / "silver"

    if failure == "missing_config":
        coverage_config.unlink()

    else:
        document = json.loads(coverage_config.read_text(encoding="utf-8"))

        document["dataset"] = "incorrect_dataset"

        coverage_config.write_text(
            json.dumps(document),
            encoding="utf-8",
        )

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices"
        ) as mock_transform,
        pytest.raises(
            expected_exception,
            match=expected_message,
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    mock_transform.assert_not_called()

    assert not (silver_dir / "fuel_prices.parquet").exists()


@pytest.mark.parametrize(
    ("failure", "expected_message"),
    [
        (
            "unexpected_missing_price",
            "Unexpected missing prices",
        ),
        (
            "missing_record",
            "Missing expected record keys",
        ),
        (
            "duplicate_record",
            "Duplicate record keys",
        ),
        (
            "unexpected_series",
            "Unexpected record keys",
        ),
    ],
)
def test_pipeline_rejects_invalid_monthly_coverage(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
    failure: str,
    expected_message: str,
) -> None:
    silver_dir = tmp_path / "silver"

    if failure == "unexpected_missing_price":
        annual_records[0] = replace(
            annual_records[0],
            raw_price=None,
            price_cents_per_litre=None,
            price_zar_per_litre=None,
            is_missing=True,
        )

    elif failure == "missing_record":
        annual_records.pop()

    elif failure == "duplicate_record":
        annual_records.append(annual_records[0])

    elif failure == "unexpected_series":
        annual_records[0] = replace(
            annual_records[0],
            series_id="unknown_series",
        )

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=annual_records,
        ),
        patch("za_fuel_pipeline.pipeline.silver.run_quality_checks") as mock_quality,
        patch("za_fuel_pipeline.pipeline.silver.write_fuel_prices") as mock_writer,
        pytest.raises(
            ValueError,
            match=expected_message,
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    mock_quality.assert_not_called()
    mock_writer.assert_not_called()

    assert not (silver_dir / "fuel_prices.parquet").exists()


def test_pipeline_accepts_documented_missing_month(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
) -> None:
    records = [
        replace(
            record,
            raw_price=None,
            price_cents_per_litre=None,
            price_zar_per_litre=None,
            is_missing=True,
        )
        if record.month == 12
        else record
        for record in annual_records
    ]

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert result.quality_report.passed
    assert result.quality_report.total_records == 84
    assert result.quality_report.available_records == 77
    assert result.quality_report.missing_records == 7
    assert result.quality_report.warning_count == 7
    assert result.quality_report.error_count == 0

    table = pq.read_table(result.output_path)

    assert table.num_rows == 84
    assert table["price_zar_per_litre"].null_count == 7


@pytest.mark.parametrize(
    ("failure", "expected_message"),
    [
        (
            "modified_pdf",
            "Source checksum mismatch",
        ),
        (
            "missing_record",
            "Missing expected record keys",
        ),
    ],
)
def test_strict_validation_preserves_existing_output(
    bronze_dir: Path,
    annual_records: list[FuelPriceRecord],
    source_config: Path,
    coverage_config: Path,
    tmp_path: Path,
    failure: str,
    expected_message: str,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=annual_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    original_checksum = calculate_checksum(result.output_path)

    original_reports = set((silver_dir / "quality_reports").glob("*.json"))

    if failure == "modified_pdf":
        (bronze_dir / "fuel_price_history_2022.pdf").write_bytes(
            b"Modified PDF content"
        )

    elif failure == "missing_record":
        annual_records.pop()

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=annual_records,
        ),
        pytest.raises(
            ValueError,
            match=expected_message,
        ),
    ):
        run_silver_pipeline(
            bronze_dir,
            silver_dir,
            source_config=source_config,
            coverage_config=coverage_config,
        )

    assert calculate_checksum(result.output_path) == original_checksum

    assert set((silver_dir / "quality_reports").glob("*.json")) == original_reports
