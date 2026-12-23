from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest

from za_fuel_pipeline.load.silver_schema import FUEL_PRICE_SCHEMA
from za_fuel_pipeline.load.silver_writer import (
    build_fuel_price_table,
    verify_parquet_file,
    write_fuel_prices,
)
from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord


def test_build_table(
    valid_records: list[FuelPriceRecord],
) -> None:
    table = build_fuel_price_table(valid_records)

    assert table.num_rows == 14
    assert table.num_columns == 22
    assert table.schema.equals(
        FUEL_PRICE_SCHEMA,
        check_metadata=True,
    )


def test_empty_dataset_rejected() -> None:
    with pytest.raises(ValueError, match="validation errors"):
        build_fuel_price_table([])


def test_duplicate_records_rejected(
    valid_records: list[FuelPriceRecord],
) -> None:
    valid_records.append(valid_records[0])

    with pytest.raises(ValueError, match="validation errors"):
        build_fuel_price_table(valid_records)


def test_records_sorted(
    valid_records: list[FuelPriceRecord],
) -> None:
    table = build_fuel_price_table(list(reversed(valid_records)))

    keys = [(row["price_date"], row["series_id"]) for row in table.to_pylist()]

    assert keys == sorted(keys)


def test_original_records_unchanged(
    valid_records: list[FuelPriceRecord],
) -> None:
    original = valid_records.copy()

    build_fuel_price_table(valid_records)

    assert valid_records == original


def test_write_parquet(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "silver" / "fuel_prices.parquet"

    result = write_fuel_prices(valid_records, output)

    assert result == output
    assert output.is_file()
    assert output.stat().st_size > 0

    table = pq.read_table(output)

    assert table.num_rows == 14
    assert table.num_columns == 22


def test_schema_preserved(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    table = pq.read_table(output)

    assert table.schema.equals(
        FUEL_PRICE_SCHEMA,
        check_metadata=True,
    )


def test_decimal_precision_preserved(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    valid_records[0] = replace(
        valid_records[0],
        raw_price="1014.788",
        price_cents_per_litre=Decimal("1014.788"),
        price_zar_per_litre=Decimal("10.14788"),
    )

    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    table = pq.read_table(output)

    row = next(
        row
        for row in table.to_pylist()
        if row["series_id"] == valid_records[0].series_id
        and row["price_date"] == valid_records[0].price_date
    )

    assert row["price_cents_per_litre"] == Decimal("1014.788")
    assert row["price_zar_per_litre"] == Decimal("10.14788")


def test_missing_values_preserved(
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

    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    table = pq.read_table(output)

    assert table["raw_price"].null_count == 1
    assert table["price_cents_per_litre"].null_count == 1
    assert table["price_zar_per_litre"].null_count == 1


def test_zstd_compression(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    metadata = pq.read_metadata(output)

    for index in range(metadata.num_row_groups):
        group = metadata.row_group(index)

        for column in range(group.num_columns):
            assert group.column(column).compression == "ZSTD"


def test_custom_compression(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(
        valid_records,
        output,
        compression="snappy",
    )

    metadata = pq.read_metadata(output)

    assert metadata.row_group(0).column(0).compression == "SNAPPY"


def test_invalid_output_extension(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="extension"):
        write_fuel_prices(
            valid_records,
            tmp_path / "fuel_prices.csv",
        )


def test_successful_replacement(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    valid_records[0] = replace(
        valid_records[0],
        raw_price="1600",
        price_cents_per_litre=Decimal("1600"),
        price_zar_per_litre=Decimal("16"),
    )

    write_fuel_prices(valid_records, output)

    actual = pq.read_table(output)
    expected = build_fuel_price_table(valid_records)

    assert actual.equals(expected, check_metadata=True)


def test_failed_write_preserves_existing_file(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    original = output.read_bytes()

    with (
        patch(
            "za_fuel_pipeline.load.silver_writer.pq.write_table",
            side_effect=OSError("Write failed"),
        ),
        pytest.raises(OSError, match="Write failed"),
    ):
        write_fuel_prices(valid_records, output)

    assert output.read_bytes() == original
    assert list(tmp_path.iterdir()) == [output]


def test_failed_verification_preserves_existing_file(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    original = output.read_bytes()

    with (
        patch(
            "za_fuel_pipeline.load.silver_writer.verify_parquet_file",
            side_effect=ValueError("Verification failed"),
        ),
        pytest.raises(ValueError, match="Verification failed"),
    ):
        write_fuel_prices(valid_records, output)

    assert output.read_bytes() == original
    assert list(tmp_path.iterdir()) == [output]


def test_no_temporary_files_after_success(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    output = tmp_path / "fuel_prices.parquet"

    write_fuel_prices(valid_records, output)

    assert list(tmp_path.iterdir()) == [output]


def test_verification_rejects_wrong_schema(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    expected = build_fuel_price_table(valid_records)

    output = tmp_path / "fuel_prices.parquet"

    pq.write_table(
        expected.drop(["source_url"]),
        output,
    )

    with pytest.raises(ValueError, match="schema verification"):
        verify_parquet_file(output, expected)


def test_verification_rejects_wrong_row_count(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    expected = build_fuel_price_table(valid_records)

    output = tmp_path / "fuel_prices.parquet"

    pq.write_table(expected.slice(0, 1), output)

    with pytest.raises(ValueError, match="row count verification"):
        verify_parquet_file(output, expected)


def test_verification_rejects_changed_contents(
    valid_records: list[FuelPriceRecord],
    tmp_path: Path,
) -> None:
    expected = build_fuel_price_table(valid_records)

    valid_records[0] = replace(
        valid_records[0],
        raw_price="1600",
        price_cents_per_litre=Decimal("1600"),
        price_zar_per_litre=Decimal("16"),
    )

    changed = build_fuel_price_table(valid_records)

    output = tmp_path / "fuel_prices.parquet"

    pq.write_table(changed, output)

    with pytest.raises(ValueError, match="content verification"):
        verify_parquet_file(output, expected)
