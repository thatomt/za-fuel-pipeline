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

dim_fuel_series = Table(
    "dim_fuel_series",
    metadata,
    Column(
        "fuel_series_key",
        Integer,
        Identity(always=True),
        primary_key=True,
    ),
    Column("series_id", String(100), nullable=False),
    Column("series_name", String(150), nullable=False),
    Column("fuel_type", String(20), nullable=False),
    Column("fuel_grade", String(30), nullable=False),
    Column("region", String(20), nullable=False),
    Column("price_basis", String(20), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("price_unit", String(20), nullable=False),
    Column("frequency", String(20), nullable=False),
    UniqueConstraint("series_id"),
    UniqueConstraint(
        "fuel_type",
        "fuel_grade",
        "region",
        "price_basis",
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
        "fuel_type IN ('petrol', 'diesel', 'paraffin')",
        name="valid_fuel_type",
    ),
    CheckConstraint(
        "length(trim(fuel_grade)) > 0",
        name="nonempty_fuel_grade",
    ),
    CheckConstraint(
        "region IN ('inland', 'coastal')",
        name="valid_region",
    ),
    CheckConstraint(
        "price_basis IN ('retail', 'wholesale', 'unverified')",
        name="valid_price_basis",
    ),
    CheckConstraint(
        "currency = 'ZAR'",
        name="valid_currency",
    ),
    CheckConstraint(
        "price_unit = 'litre'",
        name="valid_price_unit",
    ),
    CheckConstraint(
        "frequency = 'monthly'",
        name="valid_frequency",
    ),
    CheckConstraint(
        "(fuel_type = 'petrol' "
        "AND fuel_grade IN ('93', '95')) "
        "OR (fuel_type = 'diesel' "
        "AND fuel_grade IN ('50ppm', '500ppm')) "
        "OR (fuel_type = 'paraffin' "
        "AND fuel_grade = 'illuminating')",
        name="consistent_fuel_grade",
    ),
    CheckConstraint(
        "(fuel_type = 'petrol' AND price_basis = 'retail') "
        "OR (fuel_type = 'diesel' AND price_basis = 'wholesale') "
        "OR (fuel_type = 'paraffin' "
        "AND price_basis IN ('retail', 'wholesale', 'unverified'))",
        name="consistent_price_basis",
    ),
    comment=(
        "Standardized fuel series dimension supporting "
        "fuel type, grade, region and price basis analysis."
    ),
)
