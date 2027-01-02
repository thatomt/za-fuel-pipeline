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
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)

from za_fuel_pipeline.database.schema.metadata import metadata

fact_cpi_observations = Table(
    "fact_cpi_observations",
    metadata,
    Column(
        "cpi_observation_key",
        BigInteger,
        Identity(always=True),
        primary_key=True,
        nullable=False,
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
        "cpi_series_key",
        Integer,
        ForeignKey(
            "dim_cpi_series.cpi_series_key",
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
        "raw_index_value",
        Text,
        nullable=True,
    ),
    Column(
        "index_value",
        Numeric(18, 6),
        nullable=True,
    ),
    Column(
        "mom_inflation_pct",
        Numeric(24, 10),
        nullable=True,
    ),
    Column(
        "yoy_inflation_pct",
        Numeric(24, 10),
        nullable=True,
    ),
    Column(
        "is_missing",
        Boolean,
        nullable=False,
    ),
    Column(
        "source_description",
        Text,
        nullable=True,
    ),
    Column(
        "source_detail",
        Text,
        nullable=True,
    ),
    Column(
        "source_start_period",
        String(20),
        nullable=False,
    ),
    Column(
        "source_workbook",
        String(255),
        nullable=False,
    ),
    Column(
        "source_worksheet",
        String(100),
        nullable=False,
    ),
    Column(
        "source_row",
        Integer,
        nullable=False,
    ),
    Column(
        "source_period_header",
        String(8),
        nullable=False,
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    ),
    UniqueConstraint(
        "date_key",
        "cpi_series_key",
    ),
    CheckConstraint(
        """
        (
            is_missing
            AND raw_index_value IS NULL
            AND index_value IS NULL
            AND mom_inflation_pct IS NULL
            AND yoy_inflation_pct IS NULL
        )
        OR
        (
            NOT is_missing
            AND raw_index_value IS NOT NULL
            AND index_value IS NOT NULL
        )
        """,
        name="consistent_missing_observation",
    ),
    CheckConstraint(
        """
        index_value IS NULL
        OR (
            index_value > 0
            AND index_value <> 'NaN'::numeric
        )
        """,
        name="positive_index_value",
    ),
    CheckConstraint(
        """
        mom_inflation_pct IS NULL
        OR (
            mom_inflation_pct > -100
            AND mom_inflation_pct <> 'NaN'::numeric
        )
        """,
        name="valid_mom_inflation",
    ),
    CheckConstraint(
        """
        yoy_inflation_pct IS NULL
        OR (
            yoy_inflation_pct > -100
            AND yoy_inflation_pct <> 'NaN'::numeric
        )
        """,
        name="valid_yoy_inflation",
    ),
    CheckConstraint(
        """
        raw_index_value IS NULL
        OR length(trim(raw_index_value)) > 0
        """,
        name="nonempty_raw_index_value",
    ),
    CheckConstraint(
        """
        length(trim(source_start_period)) > 0
        """,
        name="nonempty_source_start_period",
    ),
    CheckConstraint(
        """
        length(trim(source_workbook)) > 0
        """,
        name="nonempty_source_workbook",
    ),
    CheckConstraint(
        """
        length(trim(source_worksheet)) > 0
        """,
        name="nonempty_source_worksheet",
    ),
    CheckConstraint(
        "source_row >= 2",
        name="valid_source_row",
    ),
    CheckConstraint(
        """
        source_period_header
        ~ '^MO(0[1-9]|1[0-2])(19[0-9]{2}|20[0-9]{2}|2100)$'
        """,
        name="valid_source_period_header",
    ),
    CheckConstraint(
        """
        source_period_header =
            'MO'
            || lpad((date_key % 100)::text, 2, '0')
            || (date_key / 100)::text
        """,
        name="consistent_source_period",
    ),
    CheckConstraint(
        "updated_at >= created_at",
        name="consistent_timestamps",
    ),
    Index(
        "ix_fact_cpi_observations_series_date",
        "cpi_series_key",
        "date_key",
    ),
    Index(
        "ix_fact_cpi_observations_source_key",
        "source_key",
    ),
    comment=(
        "Monthly South African CPI observations, including published "
        "index values, calculated inflation rates and source provenance."
    ),
)
