from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Integer,
    SmallInteger,
    String,
    Table,
    UniqueConstraint,
)

from za_fuel_pipeline.database.schema.metadata import metadata

dim_date = Table(
    "dim_date",
    metadata,
    Column(
        "date_key",
        Integer,
        primary_key=True,
        autoincrement=False,
    ),
    Column(
        "calendar_date",
        Date,
        nullable=False,
        unique=True,
    ),
    Column("year", SmallInteger, nullable=False),
    Column("month", SmallInteger, nullable=False),
    Column("month_name", String(9), nullable=False),
    Column("month_abbreviation", String(3), nullable=False),
    Column("quarter", SmallInteger, nullable=False),
    Column("quarter_label", String(2), nullable=False),
    Column("half_year", SmallInteger, nullable=False),
    Column("year_month", String(7), nullable=False),
    Column("year_quarter", String(7), nullable=False),
    Column("days_in_month", SmallInteger, nullable=False),
    Column("is_leap_year", Boolean, nullable=False),
    UniqueConstraint("year", "month"),
    CheckConstraint(
        "year BETWEEN 1900 AND 2100",
        name="valid_year",
    ),
    CheckConstraint(
        "month BETWEEN 1 AND 12",
        name="valid_month",
    ),
    CheckConstraint(
        "quarter BETWEEN 1 AND 4",
        name="valid_quarter",
    ),
    CheckConstraint(
        "half_year BETWEEN 1 AND 2",
        name="valid_half_year",
    ),
    CheckConstraint(
        "days_in_month BETWEEN 28 AND 31",
        name="valid_days_in_month",
    ),
    CheckConstraint(
        "date_key = year * 100 + month",
        name="consistent_date_key",
    ),
    CheckConstraint(
        "EXTRACT(DAY FROM calendar_date) = 1",
        name="first_day_of_month",
    ),
    CheckConstraint(
        "EXTRACT(YEAR FROM calendar_date) = year",
        name="consistent_year",
    ),
    CheckConstraint(
        "EXTRACT(MONTH FROM calendar_date) = month",
        name="consistent_month",
    ),
    CheckConstraint(
        "EXTRACT(QUARTER FROM calendar_date) = quarter",
        name="consistent_quarter",
    ),
    CheckConstraint(
        "half_year = CASE WHEN month <= 6 THEN 1 ELSE 2 END",
        name="consistent_half_year",
    ),
    CheckConstraint(
        "quarter_label = 'Q' || CAST(quarter AS TEXT)",
        name="consistent_quarter_label",
    ),
    CheckConstraint(
        "year_month = TO_CHAR(calendar_date, 'YYYY-MM')",
        name="consistent_year_month",
    ),
    CheckConstraint(
        "year_quarter = CAST(year AS TEXT) || '-Q' || CAST(quarter AS TEXT)",
        name="consistent_year_quarter",
    ),
    CheckConstraint(
        "is_leap_year = (year % 4 = 0 AND (year % 100 <> 0 OR year % 400 = 0))",
        name="consistent_leap_year",
    ),
    CheckConstraint(
        "days_in_month = EXTRACT(DAY FROM "
        "(calendar_date + INTERVAL '1 month' - INTERVAL '1 day'))",
        name="consistent_days_in_month",
    ),
    comment="Shared monthly calendar dimension for fuel and CPI analysis.",
)
