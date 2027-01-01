from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY

from za_fuel_pipeline.database.schema.metadata import metadata

fact_fuel_prices = Table(
    "fact_fuel_prices",
    metadata,
    Column(
        "fuel_price_key",
        BigInteger,
        Identity(always=True),
        primary_key=True,
    ),
    Column(
        "date_key",
        Integer,
        ForeignKey(
            "dim_date.date_key",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "fuel_series_key",
        Integer,
        ForeignKey(
            "dim_fuel_series.fuel_series_key",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "source_key",
        BigInteger,
        ForeignKey(
            "dim_source.source_key",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column(
        "raw_price",
        Text,
        nullable=True,
    ),
    Column(
        "price_cents_per_litre",
        Numeric(12, 3),
        nullable=True,
    ),
    Column(
        "price_zar_per_litre",
        Numeric(12, 5),
        nullable=True,
    ),
    Column(
        "is_missing",
        Boolean,
        nullable=False,
    ),
    Column(
        "source_region",
        String(50),
        nullable=False,
    ),
    Column(
        "source_product",
        String(200),
        nullable=False,
    ),
    Column(
        "source_page",
        Integer,
        nullable=False,
    ),
    Column(
        "source_table",
        Integer,
        nullable=False,
    ),
    Column(
        "source_rows",
        ARRAY(Integer),
        nullable=False,
    ),
    Column(
        "source_column",
        SmallInteger,
        nullable=False,
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    ),
    UniqueConstraint(
        "date_key",
        "fuel_series_key",
    ),
    CheckConstraint(
        """
        (
            is_missing
            AND raw_price IS NULL
            AND price_cents_per_litre IS NULL
            AND price_zar_per_litre IS NULL
        )
        OR
        (
            NOT is_missing
            AND raw_price IS NOT NULL
            AND price_cents_per_litre IS NOT NULL
            AND price_zar_per_litre IS NOT NULL
        )
        """,
        name="consistent_missing_price",
    ),
    CheckConstraint(
        """
        price_cents_per_litre IS NULL
        OR (
            price_cents_per_litre > 0
            AND price_cents_per_litre <> 'NaN'::numeric
        )
        """,
        name="positive_cents_price",
    ),
    CheckConstraint(
        """
        price_zar_per_litre IS NULL
        OR (
            price_zar_per_litre > 0
            AND price_zar_per_litre <> 'NaN'::numeric
        )
        """,
        name="positive_zar_price",
    ),
    CheckConstraint(
        """
        price_cents_per_litre IS NULL
        OR price_zar_per_litre IS NULL
        OR price_cents_per_litre
            = price_zar_per_litre * 100
        """,
        name="consistent_price_conversion",
    ),
    CheckConstraint(
        """
        raw_price IS NULL
        OR length(trim(raw_price)) > 0
        """,
        name="nonempty_raw_price",
    ),
    CheckConstraint(
        "length(trim(source_region)) > 0",
        name="nonempty_source_region",
    ),
    CheckConstraint(
        "length(trim(source_product)) > 0",
        name="nonempty_source_product",
    ),
    CheckConstraint(
        "source_page >= 1",
        name="valid_source_page",
    ),
    CheckConstraint(
        "source_table >= 1",
        name="valid_source_table",
    ),
    CheckConstraint(
        """
        CASE
            WHEN array_ndims(source_rows) = 1
            THEN (
                cardinality(source_rows) > 0
                AND array_position(
                    source_rows, NULL
                ) IS NULL
                AND 0 <= ALL(source_rows)
            )
            ELSE FALSE
        END
        """,
        name="valid_source_rows",
    ),
    CheckConstraint(
        "source_column >= 1",
        name="valid_source_column",
    ),
    CheckConstraint(
        "updated_at >= created_at",
        name="consistent_timestamps",
    ),
    Index(
        "ix_fact_fuel_prices_series_date",
        "fuel_series_key",
        "date_key",
    ),
    Index(
        "ix_fact_fuel_prices_source_key",
        "source_key",
    ),
    comment=(
        "Monthly South African fuel price observations "
        "at the date and fuel series grain, with "
        "original source provenance."
    ),
)
