import logging
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from za_fuel_pipeline.load.cpi_silver_schema import (
    CPI_SILVER_SCHEMA,
)
from za_fuel_pipeline.transform.cpi_records import (
    CpiObservation,
)
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeriesRegistry,
)
from za_fuel_pipeline.transform.inflation import (
    DEFAULT_DECIMAL_PLACES,
    validate_decimal_places,
)
from za_fuel_pipeline.validation.cpi_quality import (
    validate_cpi_observations,
)

logger = logging.getLogger(__name__)

DEFAULT_COMPRESSION = "zstd"

DEFAULT_OUTPUT_PATH = Path("data/silver/inflation/cpi_observations.parquet")

SUPPORTED_COMPRESSIONS = frozenset(
    {
        "zstd",
        "snappy",
        "gzip",
        "none",
    }
)


def validate_compression(compression: str) -> None:
    """Validate the requested Parquet compression codec."""

    if compression not in SUPPORTED_COMPRESSIONS:
        raise ValueError(f"Unsupported Parquet compression: {compression!r}.")

    if compression != "none" and not pa.Codec.is_available(compression):
        raise ValueError(f"Parquet compression codec is unavailable: {compression}.")


def build_cpi_observation_table(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> pa.Table:
    """Build a validated and deterministically ordered Arrow table."""

    validate_decimal_places(decimal_places)

    report = validate_cpi_observations(
        records,
        registry,
        decimal_places,
    )

    if not report.passed:
        raise ValueError(
            f"Cannot build CPI Silver table: {report.error_count} validation errors."
        )

    ordered_records = sorted(
        records,
        key=lambda record: record.primary_key,
    )

    rows = [asdict(record) for record in ordered_records]

    table = pa.Table.from_pylist(
        rows,
        schema=CPI_SILVER_SCHEMA,
    )

    table.validate(full=True)

    if table.num_rows != len(records):
        raise ValueError("CPI Arrow table record count mismatch.")

    if not table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    ):
        raise ValueError("CPI Arrow table schema mismatch.")

    for field in CPI_SILVER_SCHEMA:
        column = table.column(field.name)

        if not field.nullable and column.null_count:
            raise ValueError(
                f"Unexpected null values in required CPI column: {field.name}."
            )

    if table.to_pylist() != rows:
        raise ValueError("CPI Arrow conversion changed observation values.")

    logger.info(
        "Built CPI Arrow table: %d rows, %d columns.",
        table.num_rows,
        table.num_columns,
    )

    return table


def verify_cpi_parquet_file(
    file_path: Path,
    expected_table: pa.Table,
) -> None:
    """Verify a persisted CPI Parquet file against its source table."""

    if not file_path.is_file():
        raise FileNotFoundError(f"CPI Parquet file not found: {file_path}")

    with pq.ParquetFile(file_path) as parquet_file:
        restored_table = parquet_file.read()

    restored_table.validate(full=True)

    if not restored_table.schema.equals(
        CPI_SILVER_SCHEMA,
        check_metadata=True,
    ):
        raise ValueError("Persisted CPI Parquet schema mismatch.")

    if not restored_table.schema.equals(
        expected_table.schema,
        check_metadata=True,
    ):
        raise ValueError("CPI Parquet round-trip schema mismatch.")

    if restored_table.num_rows != expected_table.num_rows:
        raise ValueError("CPI Parquet round-trip record count mismatch.")

    if not restored_table.equals(
        expected_table,
        check_metadata=True,
    ):
        raise ValueError("CPI Parquet round-trip value mismatch.")

    logger.info(
        "Verified CPI Parquet file: %s (%d records).",
        file_path,
        restored_table.num_rows,
    )


def write_cpi_observations(
    records: list[CpiObservation],
    registry: CpiSeriesRegistry,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    compression: str = DEFAULT_COMPRESSION,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> Path:
    """Safely persist validated CPI observations as Parquet."""

    if output_path.suffix.lower() != ".parquet":
        raise ValueError("CPI Silver output must use the .parquet extension.")

    validate_compression(compression)

    table = build_cpi_observation_table(
        records,
        registry,
        decimal_places,
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = output_path.with_name(f".{output_path.name}.{uuid4().hex}.part")

    parquet_compression = None if compression == "none" else compression

    try:
        pq.write_table(
            table,
            temporary_path,
            compression=parquet_compression,
            use_dictionary=True,
            write_statistics=True,
            version="2.6",
            store_schema=True,
        )

        verify_cpi_parquet_file(
            temporary_path,
            table,
        )

        temporary_path.replace(output_path)

    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    logger.info(
        "CPI Silver Parquet saved: %s (%d bytes).",
        output_path,
        output_path.stat().st_size,
    )

    return output_path
