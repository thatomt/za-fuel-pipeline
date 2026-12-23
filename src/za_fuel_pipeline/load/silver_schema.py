import pyarrow as pa

SILVER_SCHEMA_VERSION = "1.0"

FUEL_PRICE_SCHEMA = pa.schema(
    [
        pa.field("price_date", pa.date32(), nullable=False),
        pa.field("year", pa.int16(), nullable=False),
        pa.field("month", pa.int8(), nullable=False),
        pa.field("series_id", pa.string(), nullable=False),
        pa.field("fuel_type", pa.string(), nullable=False),
        pa.field("fuel_grade", pa.string(), nullable=False),
        pa.field("region", pa.string(), nullable=False),
        pa.field("source_region", pa.string(), nullable=False),
        pa.field("source_product", pa.string(), nullable=False),
        pa.field("price_basis", pa.string(), nullable=False),
        pa.field("raw_price", pa.string(), nullable=True),
        pa.field(
            "price_cents_per_litre",
            pa.decimal128(12, 3),
            nullable=True,
        ),
        pa.field(
            "price_zar_per_litre",
            pa.decimal128(12, 5),
            nullable=True,
        ),
        pa.field("is_missing", pa.bool_(), nullable=False),
        pa.field("source_dataset_id", pa.string(), nullable=False),
        pa.field("source_file", pa.string(), nullable=False),
        pa.field("source_url", pa.string(), nullable=False),
        pa.field("source_sha256", pa.string(), nullable=False),
        pa.field("source_page", pa.int32(), nullable=False),
        pa.field("source_table", pa.int32(), nullable=False),
        pa.field(
            "source_rows",
            pa.list_(pa.field("element", pa.int32(), nullable=False)),
            nullable=False,
        ),
        pa.field("source_column", pa.int8(), nullable=False),
    ],
    metadata={
        b"schema_version": SILVER_SCHEMA_VERSION.encode("utf-8"),
        b"dataset": b"fuel_prices",
        b"layer": b"silver",
        b"country": b"South Africa",
        b"currency": b"ZAR",
        b"frequency": b"monthly",
        b"primary_key": b"price_date,series_id",
        b"source_row_indexing": b"zero-based",
        b"source_column_indexing": b"zero-based",
    },
)
