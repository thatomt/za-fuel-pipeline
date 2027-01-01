from sqlalchemy import (
    CheckConstraint,
    Column,
    Identity,
    Integer,
    String,
    Table,
    UniqueConstraint,
)

from za_fuel_pipeline.database.schema.metadata import metadata

dim_cpi_series = Table(
    "dim_cpi_series",
    metadata,
    Column(
        "cpi_series_key",
        Integer,
        Identity(always=True),
        primary_key=True,
    ),
    Column("series_id", String(100), nullable=False),
    Column("series_name", String(200), nullable=False),
    Column("series_group", String(50), nullable=False),
    Column("source_series_id", String(50), nullable=False),
    Column("source_category", String(255), nullable=False),
    Column("publication_code", String(20), nullable=False),
    Column("geography", String(100), nullable=False),
    Column("measurement_type", String(30), nullable=False),
    Column("index_base_period", String(50), nullable=False),
    Column("frequency", String(20), nullable=False),
    Column("index_unit", String(30), nullable=False),
    UniqueConstraint("series_id"),
    UniqueConstraint(
        "publication_code",
        "source_series_id",
        "source_category",
        "geography",
        "measurement_type",
        "index_base_period",
        "frequency",
        name="uq_dim_cpi_series_source_selector",
    ),
    CheckConstraint(
        "length(trim(series_id)) > 0",
        name="nonempty_series_id",
    ),
    CheckConstraint(
        "length(trim(series_name)) > 0",
        name="nonempty_series_name",
    ),
    CheckConstraint(
        "series_group IN ("
        "'headline', "
        "'food_and_beverages', "
        "'food', "
        "'beverages', "
        "'transport'"
        ")",
        name="valid_series_group",
    ),
    CheckConstraint(
        "length(trim(source_series_id)) > 0",
        name="nonempty_source_series_id",
    ),
    CheckConstraint(
        "length(trim(source_category)) > 0",
        name="nonempty_source_category",
    ),
    CheckConstraint(
        "publication_code = 'P0141'",
        name="valid_publication_code",
    ),
    CheckConstraint(
        "geography = 'All urban areas'",
        name="valid_geography",
    ),
    CheckConstraint(
        "measurement_type = 'Index'",
        name="valid_measurement_type",
    ),
    CheckConstraint(
        "length(trim(index_base_period)) > 0",
        name="nonempty_index_base_period",
    ),
    CheckConstraint(
        "frequency = 'monthly'",
        name="valid_frequency",
    ),
    CheckConstraint(
        "index_unit = 'index_points'",
        name="valid_index_unit",
    ),
    comment=(
        "Standardized CPI series dimension preserving "
        "Statistics South Africa classifications and "
        "source series metadata."
    ),
)
