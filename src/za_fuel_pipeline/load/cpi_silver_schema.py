import pyarrow as pa

CPI_SILVER_SCHEMA_VERSION = "1.0"

CPI_INDEX_PRECISION = 18
CPI_INDEX_SCALE = 6

INFLATION_RATE_PRECISION = 24
INFLATION_RATE_SCALE = 10


CPI_SILVER_SCHEMA = pa.schema(
    [
        pa.field(
            "observation_date",
            pa.date32(),
            nullable=False,
        ),
        pa.field(
            "year",
            pa.int16(),
            nullable=False,
        ),
        pa.field(
            "month",
            pa.int8(),
            nullable=False,
        ),
        pa.field(
            "series_id",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "series_name",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "series_group",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_series_id",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_category",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_description",
            pa.string(),
            nullable=True,
        ),
        pa.field(
            "source_detail",
            pa.string(),
            nullable=True,
        ),
        pa.field(
            "geography",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "measurement_type",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "index_base_period",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "frequency",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_start_period",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "raw_index_value",
            pa.string(),
            nullable=True,
        ),
        pa.field(
            "index_value",
            pa.decimal128(
                CPI_INDEX_PRECISION,
                CPI_INDEX_SCALE,
            ),
            nullable=True,
        ),
        pa.field(
            "mom_inflation_pct",
            pa.decimal128(
                INFLATION_RATE_PRECISION,
                INFLATION_RATE_SCALE,
            ),
            nullable=True,
        ),
        pa.field(
            "yoy_inflation_pct",
            pa.decimal128(
                INFLATION_RATE_PRECISION,
                INFLATION_RATE_SCALE,
            ),
            nullable=True,
        ),
        pa.field(
            "is_missing",
            pa.bool_(),
            nullable=False,
        ),
        pa.field(
            "source_dataset_id",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_file",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_url",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_sha256",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_workbook",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_worksheet",
            pa.string(),
            nullable=False,
        ),
        pa.field(
            "source_row",
            pa.int32(),
            nullable=False,
        ),
        pa.field(
            "source_period_header",
            pa.string(),
            nullable=False,
        ),
    ],
    metadata={
        b"schema_version": (CPI_SILVER_SCHEMA_VERSION.encode("utf-8")),
        b"dataset": b"inflation",
        b"layer": b"silver",
        b"provider": b"Statistics South Africa",
        b"publication_code": b"P0141",
        b"country": b"South Africa",
        b"geography": b"All urban areas",
        b"measurement_type": b"Index",
        b"index_base_period": b"Dec 2024 = 100",
        b"frequency": b"monthly",
        b"primary_key": b"observation_date,series_id",
        b"index_unit": b"index_points",
        b"inflation_rate_unit": b"percentage",
        b"inflation_rate_method": (b"Calculated from published CPI indices"),
        b"source_row_indexing": b"one-based",
        b"source_period_header_format": b"MOMMYYYY",
    },
)
