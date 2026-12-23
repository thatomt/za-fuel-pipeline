import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest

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

    (directory / "fuel_price_history_2022.json").write_text(
        json.dumps({"year": 2022}),
        encoding="utf-8",
    )

    return directory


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
    mock_transform.assert_called_once_with({"year": 2022})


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
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            silver_dir,
        )

    assert result.source_count == 1
    assert result.output_path.is_file()
    assert result.quality_report_path.is_file()
    assert result.quality_report.passed
    assert result.duration_seconds >= 0

    table = pq.read_table(result.output_path)

    assert table.num_rows == 14
    assert table.num_columns == 22


def test_pipeline_preserves_warnings(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
        )

    assert result.quality_report.passed
    assert result.quality_report.warning_count == 1
    assert result.output_path.is_file()


def test_failed_validation_saves_report(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"
    valid_records.append(valid_records[0])

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=valid_records,
        ),
        pytest.raises(
            ValueError,
            match="Silver pipeline stopped",
        ),
    ):
        run_silver_pipeline(bronze_dir, silver_dir)

    reports = list((silver_dir / "quality_reports").glob("*.json"))

    assert len(reports) == 1

    document = json.loads(reports[0].read_text(encoding="utf-8"))

    assert document["validation_passed"] is False
    assert document["summary"]["error_count"] > 0
    assert not (silver_dir / "fuel_prices.parquet").exists()


def test_failed_validation_preserves_existing_output(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ):
        result = run_silver_pipeline(bronze_dir, silver_dir)

    original = result.output_path.read_bytes()

    valid_records.append(valid_records[0])

    with (
        patch(
            "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
            return_value=valid_records,
        ),
        pytest.raises(ValueError, match="validation errors"),
    ):
        run_silver_pipeline(bronze_dir, silver_dir)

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
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ):
        result = run_silver_pipeline(
            bronze_dir,
            tmp_path / "silver",
            threshold=Decimal("15"),
            compression="snappy",
        )

    document = json.loads(result.quality_report_path.read_text(encoding="utf-8"))

    assert document["configuration"] == {
        "monthly_change_threshold_percentage": "15",
    }

    metadata = pq.read_metadata(result.output_path)

    assert metadata.row_group(0).column(0).compression == "SNAPPY"


def test_repeated_pipeline_execution(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    silver_dir = tmp_path / "silver"

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
    ):
        first = run_silver_pipeline(bronze_dir, silver_dir)
        second = run_silver_pipeline(bronze_dir, silver_dir)

    assert first.output_path == second.output_path

    assert first.quality_report_path != second.quality_report_path

    assert first.quality_report_path.is_file()
    assert second.quality_report_path.is_file()

    assert pq.read_table(second.output_path).num_rows == 14


def test_cli_success(
    bronze_dir: Path,
    valid_records: list[FuelPriceRecord],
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
        ],
    )

    with patch(
        "za_fuel_pipeline.pipeline.silver.transform_fuel_prices",
        return_value=valid_records,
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
