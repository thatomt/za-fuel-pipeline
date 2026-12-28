from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from za_fuel_pipeline.load.cpi_silver_schema import (
    CPI_SILVER_SCHEMA,
)
from za_fuel_pipeline.load.cpi_silver_writer import (
    DEFAULT_COMPRESSION,
    DEFAULT_OUTPUT_PATH,
    SUPPORTED_COMPRESSIONS,
    build_cpi_observation_table,
    validate_compression,
    verify_cpi_parquet_file,
    write_cpi_observations,
)
from za_fuel_pipeline.transform.cpi_records import (
    CpiObservation,
)
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeriesRegistry,
    load_cpi_series_registry,
)
from za_fuel_pipeline.transform.inflation import (
    calculate_inflation,
)


@pytest.fixture
def registry() -> CpiSeriesRegistry:
    """Load the version-controlled CPI series registry."""

    return load_cpi_series_registry()


@pytest.fixture
def records() -> list[CpiObservation]:
    """Create valid observations without external source files."""

    first = CpiObservation(
        observation_date=date(2024, 12, 1),
        year=2024,
        month=12,
        series_id="headline_cpi",
        series_name="Headline CPI",
        series_group="headline",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        source_description="",
        source_detail=None,
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        source_start_period="2008 01",
        raw_index_value="100",
        index_value=Decimal("100"),
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=False,
        source_dataset_id="cpi_history_test",
        source_file="cpi_history_test.zip",
        source_url="https://www.statssa.gov.za/test.zip",
        source_sha256="a" * 64,
        source_workbook="CPI history.xlsx",
        source_worksheet="Excel table from 2008",
        source_row=14,
        source_period_header="MO122024",
    )

    second = replace(
        first,
        observation_date=date(2025, 1, 1),
        year=2025,
        month=1,
        raw_index_value="101.2",
        index_value=Decimal("101.2"),
        source_period_header="MO012025",
    )

    third = replace(
        second,
        observation_date=date(2025, 2, 1),
        month=2,
        raw_index_value="100.8",
        index_value=Decimal("100.8"),
        source_period_header="MO022025",
    )

    return calculate_inflation([first, second, third])


@pytest.fixture
def table(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> pa.Table:
    """Create a valid CPI Arrow table."""

    return build_cpi_observation_table(
        records,
        registry,
    )


@pytest.fixture
def parquet_path(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> Path:
    """Create a valid temporary Parquet dataset."""

    return write_cpi_observations(
        records,
        registry,
        tmp_path / "cpi_observations.parquet",
    )


# Writer configuration


def test_default_compression() -> None:
    assert DEFAULT_COMPRESSION == "zstd"


def test_default_output_path() -> None:
    assert DEFAULT_OUTPUT_PATH == Path("data/silver/inflation/cpi_observations.parquet")


def test_supported_compressions() -> None:
    assert SUPPORTED_COMPRESSIONS == {
        "zstd",
        "snappy",
        "gzip",
        "none",
    }


@pytest.mark.parametrize(
    "compression",
    ["zstd", "snappy", "gzip", "none"],
)
def test_supported_compression_validation(
    compression: str,
) -> None:
    if compression != "none" and not pa.Codec.is_available(compression):
        pytest.skip("Compression codec unavailable.")

    validate_compression(compression)


@pytest.mark.parametrize(
    "compression",
    ["invalid", "", "ZSTD", "zip", "rar"],
)
def test_unsupported_compression_rejected(
    compression: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="Unsupported Parquet compression",
    ):
        validate_compression(compression)


def test_unavailable_compression_rejected() -> None:
    with patch("za_fuel_pipeline.load.cpi_silver_writer.pa.Codec") as codec:
        codec.is_available.return_value = False

        with pytest.raises(
            ValueError,
            match="codec is unavailable",
        ):
            validate_compression("zstd")


# Arrow table construction


def test_build_valid_table(
    table: pa.Table,
) -> None:
    assert table.num_rows == 3
    assert table.num_columns == 28

    assert table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    )

    table.validate(full=True)


def test_table_preserves_observation_values(
    table: pa.Table,
    records: list[CpiObservation],
) -> None:
    assert table.to_pylist() == [asdict(record) for record in records]


def test_deterministic_table_ordering(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    first = build_cpi_observation_table(
        records,
        registry,
    )

    second = build_cpi_observation_table(
        list(reversed(records)),
        registry,
    )

    assert first.equals(
        second,
        check_metadata=True,
    )


def test_input_records_not_modified(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    reversed_records = list(reversed(records))
    original = reversed_records.copy()

    build_cpi_observation_table(
        reversed_records,
        registry,
    )

    assert reversed_records == original


def test_required_columns_have_no_nulls(
    table: pa.Table,
) -> None:
    for field in CPI_SILVER_SCHEMA:
        if not field.nullable:
            assert table.column(field.name).null_count == 0


def test_expected_rate_nulls(
    table: pa.Table,
) -> None:
    assert table.column("index_value").null_count == 0

    assert table.column("mom_inflation_pct").null_count == 1

    assert table.column("yoy_inflation_pct").null_count == 3


def test_decimal_types_preserved(
    table: pa.Table,
) -> None:
    values = table.column("index_value").to_pylist()

    assert all(isinstance(value, Decimal) for value in values)

    assert values == [
        Decimal("100"),
        Decimal("101.2"),
        Decimal("100.8"),
    ]


@pytest.mark.parametrize(
    "decimal_places",
    [0, 2, 4, 6, 10],
)
def test_supported_inflation_precision(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    decimal_places: int,
) -> None:
    recalculated = calculate_inflation(
        records,
        decimal_places,
    )

    table = build_cpi_observation_table(
        recalculated,
        registry,
        decimal_places,
    )

    assert table.to_pylist() == [asdict(record) for record in recalculated]


@pytest.mark.parametrize(
    "decimal_places",
    [-1, 11, True, 2.5, "4", None],
)
def test_invalid_inflation_precision(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    decimal_places: Any,
) -> None:
    with pytest.raises(ValueError):
        build_cpi_observation_table(
            records,
            registry,
            decimal_places,
        )


# Data quality rejection


def test_empty_dataset_rejected(
    registry: CpiSeriesRegistry,
) -> None:
    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            [],
            registry,
        )


def test_duplicate_records_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    duplicated = records + [records[0]]

    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            duplicated,
            registry,
        )


@pytest.mark.parametrize(
    "value",
    [
        Decimal("-100"),
        Decimal("0"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_index_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    value: Decimal,
) -> None:
    corrupted = records.copy()

    corrupted[0] = replace(
        corrupted[0],
        index_value=value,
    )

    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            corrupted,
            registry,
        )


def test_incorrect_inflation_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    corrupted = records.copy()

    corrupted[1] = replace(
        corrupted[1],
        mom_inflation_pct=Decimal("99"),
    )

    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            corrupted,
            registry,
        )


def test_invalid_series_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    corrupted = records.copy()

    corrupted[0] = replace(
        corrupted[0],
        series_id="unknown_series",
    )

    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            corrupted,
            registry,
        )


def test_invalid_source_checksum_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    corrupted = records.copy()

    corrupted[0] = replace(
        corrupted[0],
        source_sha256="invalid",
    )

    with pytest.raises(
        ValueError,
        match="validation errors",
    ):
        build_cpi_observation_table(
            corrupted,
            registry,
        )


# Defensive Arrow conversion checks


@pytest.mark.parametrize(
    ("attribute", "value", "message"),
    [
        (
            "num_rows",
            0,
            "record count mismatch",
        ),
        (
            "schema",
            pa.schema([]),
            "schema mismatch",
        ),
    ],
)
def test_invalid_converted_table_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    attribute: str,
    value: Any,
    message: str,
) -> None:
    with patch("za_fuel_pipeline.load.cpi_silver_writer.pa.Table") as arrow_table:
        converted = arrow_table.from_pylist.return_value

        converted.num_rows = len(records)
        converted.schema = CPI_SILVER_SCHEMA

        setattr(converted, attribute, value)

        with pytest.raises(
            ValueError,
            match=message,
        ):
            build_cpi_observation_table(
                records,
                registry,
            )


def test_unexpected_required_null_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    with patch("za_fuel_pipeline.load.cpi_silver_writer.pa.Table") as arrow_table:
        converted = arrow_table.from_pylist.return_value

        converted.num_rows = len(records)
        converted.schema = CPI_SILVER_SCHEMA
        converted.column.return_value.null_count = 1

        with pytest.raises(
            ValueError,
            match="Unexpected null values",
        ):
            build_cpi_observation_table(
                records,
                registry,
            )


def test_changed_conversion_values_rejected(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    with patch("za_fuel_pipeline.load.cpi_silver_writer.pa.Table") as arrow_table:
        converted = arrow_table.from_pylist.return_value

        converted.num_rows = len(records)
        converted.schema = CPI_SILVER_SCHEMA
        converted.column.return_value.null_count = 0
        converted.to_pylist.return_value = []

        with pytest.raises(
            ValueError,
            match="changed observation values",
        ):
            build_cpi_observation_table(
                records,
                registry,
            )


# On-disk round-trip verification


def test_verify_valid_parquet_file(
    parquet_path: Path,
    table: pa.Table,
) -> None:
    verify_cpi_parquet_file(
        parquet_path,
        table,
    )


def test_missing_parquet_file_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    with pytest.raises(
        FileNotFoundError,
        match="CPI Parquet file not found",
    ):
        verify_cpi_parquet_file(
            tmp_path / "missing.parquet",
            table,
        )


def test_corrupt_parquet_file_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "corrupt.parquet"

    path.write_bytes(b"Not a Parquet file.")

    with pytest.raises(pa.ArrowInvalid):
        verify_cpi_parquet_file(
            path,
            table,
        )


def test_persisted_schema_mismatch_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "wrong_schema.parquet"

    incorrect = pa.table({"unexpected_column": [1, 2, 3]})

    pq.write_table(
        incorrect,
        path,
    )

    with pytest.raises(
        ValueError,
        match="Persisted CPI Parquet schema mismatch",
    ):
        verify_cpi_parquet_file(
            path,
            table,
        )


def test_expected_schema_mismatch_rejected(
    parquet_path: Path,
    table: pa.Table,
) -> None:
    incorrect = table.replace_schema_metadata({b"schema_version": b"99.0"})

    with pytest.raises(
        ValueError,
        match="round-trip schema mismatch",
    ):
        verify_cpi_parquet_file(
            parquet_path,
            incorrect,
        )


def test_persisted_metadata_mismatch_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "wrong_metadata.parquet"

    incorrect = table.replace_schema_metadata({b"schema_version": b"99.0"})

    pq.write_table(
        incorrect,
        path,
    )

    with pytest.raises(
        ValueError,
        match="Persisted CPI Parquet schema mismatch",
    ):
        verify_cpi_parquet_file(
            path,
            table,
        )


def test_persisted_row_count_mismatch_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "incomplete.parquet"

    pq.write_table(
        table.slice(0, 1),
        path,
    )

    with pytest.raises(
        ValueError,
        match="record count mismatch",
    ):
        verify_cpi_parquet_file(
            path,
            table,
        )


def test_persisted_value_mismatch_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "changed_values.parquet"

    rows = table.to_pylist()

    rows[0]["index_value"] = Decimal("999")

    incorrect = pa.Table.from_pylist(
        rows,
        schema=CPI_SILVER_SCHEMA,
    )

    pq.write_table(
        incorrect,
        path,
    )

    with pytest.raises(
        ValueError,
        match="round-trip value mismatch",
    ):
        verify_cpi_parquet_file(
            path,
            table,
        )


def test_persisted_order_mismatch_rejected(
    tmp_path: Path,
    table: pa.Table,
) -> None:
    path = tmp_path / "wrong_order.parquet"

    reversed_table = table.take(pa.array([2, 1, 0]))

    pq.write_table(
        reversed_table,
        path,
    )

    with pytest.raises(
        ValueError,
        match="round-trip value mismatch",
    ):
        verify_cpi_parquet_file(
            path,
            table,
        )


# Parquet persistence


def test_write_parquet_file(
    parquet_path: Path,
    table: pa.Table,
) -> None:
    assert parquet_path.is_file()
    assert parquet_path.stat().st_size > 0

    restored = pq.read_table(parquet_path)

    assert restored.equals(
        table,
        check_metadata=True,
    )


def test_create_nested_output_directory(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    path = tmp_path / "silver" / "inflation" / "cpi_observations.parquet"

    assert not path.parent.exists()

    result = write_cpi_observations(
        records,
        registry,
        path,
    )

    assert result == path
    assert path.is_file()


@pytest.mark.parametrize(
    "filename",
    [
        "observations.csv",
        "observations.json",
        "observations.xlsx",
        "observations",
    ],
)
def test_invalid_output_extension(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    filename: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="must use the .parquet extension",
    ):
        write_cpi_observations(
            records,
            registry,
            tmp_path / filename,
        )

    assert not list(tmp_path.iterdir())


def test_uppercase_parquet_extension(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    path = tmp_path / "observations.PARQUET"

    result = write_cpi_observations(
        records,
        registry,
        path,
    )

    assert result.is_file()


@pytest.mark.parametrize(
    ("compression", "expected"),
    [
        ("zstd", "ZSTD"),
        ("snappy", "SNAPPY"),
        ("gzip", "GZIP"),
        ("none", "UNCOMPRESSED"),
    ],
)
def test_parquet_compression(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    compression: str,
    expected: str,
) -> None:
    if compression != "none" and not pa.Codec.is_available(compression):
        pytest.skip("Compression codec unavailable.")

    path = write_cpi_observations(
        records,
        registry,
        tmp_path / "observations.parquet",
        compression=compression,
    )

    with pq.ParquetFile(path) as parquet_file:
        metadata = parquet_file.metadata

        for group_index in range(metadata.num_row_groups):
            group = metadata.row_group(group_index)

            for column_index in range(group.num_columns):
                column = group.column(column_index)

                assert column.compression == expected


def test_parquet_format_version(
    parquet_path: Path,
) -> None:
    metadata = pq.read_metadata(parquet_path)

    assert metadata.format_version == "2.6"


def test_parquet_column_statistics(
    parquet_path: Path,
) -> None:
    metadata = pq.read_metadata(parquet_path)

    group = metadata.row_group(0)

    column = group.column(CPI_SILVER_SCHEMA.get_field_index("index_value"))

    assert column.statistics is not None

    assert column.statistics.min == Decimal("100")
    assert column.statistics.max == Decimal("101.2")


def test_selective_parquet_query(
    parquet_path: Path,
) -> None:
    result = pq.read_table(
        parquet_path,
        columns=[
            "observation_date",
            "index_value",
        ],
        filters=[
            (
                "observation_date",
                "=",
                date(2025, 1, 1),
            ),
        ],
    )

    assert result.num_rows == 1
    assert result.num_columns == 2

    assert result.to_pylist() == [
        {
            "observation_date": date(2025, 1, 1),
            "index_value": Decimal("101.2"),
        }
    ]


def test_successful_write_leaves_no_temporary_files(
    parquet_path: Path,
) -> None:
    assert set(parquet_path.parent.iterdir()) == {parquet_path}


def test_successful_replacement(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    updated = records.copy()

    updated[-1] = replace(
        updated[-1],
        raw_index_value="102.5",
        index_value=Decimal("102.5"),
    )

    updated = calculate_inflation(updated)

    write_cpi_observations(
        updated,
        registry,
        parquet_path,
    )

    restored = pq.read_table(parquet_path)

    assert restored.to_pylist() == [asdict(record) for record in updated]

    assert set(parquet_path.parent.iterdir()) == {parquet_path}


# Safe failure handling


def test_invalid_data_preserves_existing_file(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = parquet_path.read_bytes()

    corrupted = records + [records[0]]

    with pytest.raises(ValueError):
        write_cpi_observations(
            corrupted,
            registry,
            parquet_path,
        )

    assert parquet_path.read_bytes() == original

    assert set(parquet_path.parent.iterdir()) == {parquet_path}


def test_invalid_compression_preserves_existing_file(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = parquet_path.read_bytes()

    with pytest.raises(ValueError):
        write_cpi_observations(
            records,
            registry,
            parquet_path,
            compression="invalid",
        )

    assert parquet_path.read_bytes() == original


def test_verification_failure_preserves_existing_file(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = parquet_path.read_bytes()

    with patch(
        "za_fuel_pipeline.load.cpi_silver_writer.verify_cpi_parquet_file",
        side_effect=ValueError("Verification failed."),
    ):
        with pytest.raises(
            ValueError,
            match="Verification failed",
        ):
            write_cpi_observations(
                records,
                registry,
                parquet_path,
            )

    assert parquet_path.read_bytes() == original

    assert set(parquet_path.parent.iterdir()) == {parquet_path}


def test_replacement_failure_preserves_existing_file(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = parquet_path.read_bytes()

    with patch.object(
        Path,
        "replace",
        side_effect=OSError("Replacement failed."),
    ):
        with pytest.raises(
            OSError,
            match="Replacement failed",
        ):
            write_cpi_observations(
                records,
                registry,
                parquet_path,
            )

    assert parquet_path.read_bytes() == original

    assert set(parquet_path.parent.iterdir()) == {parquet_path}


def test_partial_write_failure_cleans_temporary_file(
    parquet_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = parquet_path.read_bytes()

    def fail_write(
        table: Any,
        where: Path,
        **kwargs: Any,
    ) -> None:
        where.write_bytes(b"Partial Parquet data.")

        raise OSError("Simulated disk failure.")

    with patch(
        "za_fuel_pipeline.load.cpi_silver_writer.pq.write_table",
        side_effect=fail_write,
    ):
        with pytest.raises(
            OSError,
            match="Simulated disk failure",
        ):
            write_cpi_observations(
                records,
                registry,
                parquet_path,
            )

    assert parquet_path.read_bytes() == original

    assert set(parquet_path.parent.iterdir()) == {parquet_path}


def test_failed_first_write_creates_no_output(
    tmp_path: Path,
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    path = tmp_path / "observations.parquet"

    with patch(
        "za_fuel_pipeline.load.cpi_silver_writer.verify_cpi_parquet_file",
        side_effect=ValueError("Verification failed."),
    ):
        with pytest.raises(ValueError):
            write_cpi_observations(
                records,
                registry,
                path,
            )

    assert not path.exists()
    assert not list(tmp_path.iterdir())
