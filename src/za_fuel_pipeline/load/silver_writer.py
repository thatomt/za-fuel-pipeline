import logging
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from za_fuel_pipeline.load.silver_schema import FUEL_PRICE_SCHEMA
from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.fuel_quality import validate_fuel_prices

logger = logging.getLogger(__name__)

DEFAULT_COMPRESSION = "zstd"


def build_fuel_price_table(
    records: list[FuelPriceRecord],
) -> pa.Table:
    """Validate records and construct a typed Arrow table."""

    report = validate_fuel_prices(records)

    if not report.passed:
        raise ValueError(
            f"Cannot build Silver table: {report.error_count} validation errors."
        )

    ordered_records = sorted(
        records,
        key=lambda record: (
            record.price_date,
            record.series_id,
        ),
    )

    table = pa.Table.from_pylist(
        [asdict(record) for record in ordered_records],
        schema=FUEL_PRICE_SCHEMA,
    )

    table.validate(full=True)

    for field in FUEL_PRICE_SCHEMA:
        if not field.nullable:
            if table[field.name].null_count:
                raise ValueError(f"Unexpected null values in {field.name}.")

    return table


def verify_parquet_file(
    file_path: Path,
    expected_table: pa.Table,
) -> None:
    """Verify the schema and contents of a written Parquet file."""

    actual_table = pq.ParquetFile(file_path).read()

    actual_table.validate(full=True)

    if not actual_table.schema.equals(
        FUEL_PRICE_SCHEMA,
        check_metadata=True,
    ):
        raise ValueError("Parquet schema verification failed.")

    if actual_table.num_rows != expected_table.num_rows:
        raise ValueError("Parquet row count verification failed.")

    if not actual_table.equals(
        expected_table,
        check_metadata=True,
    ):
        raise ValueError("Parquet content verification failed.")


def write_fuel_prices(
    records: list[FuelPriceRecord],
    output_path: Path,
    compression: str = DEFAULT_COMPRESSION,
) -> Path:
    """Write and verify a Silver fuel-price Parquet dataset."""

    if output_path.suffix.lower() != ".parquet":
        raise ValueError("Output path must have a .parquet extension.")

    table = build_fuel_price_table(records)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = output_path.with_name(f".{output_path.name}.{uuid4().hex}.part")

    try:
        pq.write_table(
            table,
            temporary_path,
            compression=compression,
            use_dictionary=True,
            write_statistics=True,
            version="2.6",
            store_schema=True,
        )

        verify_parquet_file(
            temporary_path,
            expected_table=table,
        )

        temporary_path.replace(output_path)

    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    logger.info(
        "Wrote %d fuel-price records to %s (%d bytes)",
        table.num_rows,
        output_path,
        output_path.stat().st_size,
    )

    return output_path
