import pytest
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from za_fuel_pipeline.database.schema import dim_date, metadata

EXPECTED_COLUMNS = (
    "date_key",
    "calendar_date",
    "year",
    "month",
    "month_name",
    "month_abbreviation",
    "quarter",
    "quarter_label",
    "half_year",
    "year_month",
    "year_quarter",
    "days_in_month",
    "is_leap_year",
)

EXPECTED_CHECKS = (
    "valid_year",
    "valid_month",
    "valid_quarter",
    "valid_half_year",
    "valid_days_in_month",
    "consistent_date_key",
    "first_day_of_month",
    "consistent_year",
    "consistent_month",
    "consistent_quarter",
    "consistent_half_year",
    "consistent_quarter_label",
    "consistent_year_month",
    "consistent_year_quarter",
    "consistent_leap_year",
    "consistent_days_in_month",
)


def test_table_name() -> None:
    assert dim_date.name == "dim_date"


def test_table_uses_shared_metadata() -> None:
    assert dim_date.metadata is metadata


def test_table_registered_in_metadata() -> None:
    assert metadata.tables["dim_date"] is dim_date


def test_column_count() -> None:
    assert len(dim_date.columns) == 13


def test_column_order() -> None:
    assert tuple(dim_date.columns.keys()) == EXPECTED_COLUMNS


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_columns_are_not_nullable(column_name: str) -> None:
    assert dim_date.c[column_name].nullable is False


def test_primary_key_columns() -> None:
    assert list(dim_date.primary_key.columns.keys()) == ["date_key"]


def test_primary_key_name() -> None:
    assert dim_date.primary_key.name == "pk_dim_date"


def test_date_key_does_not_autoincrement() -> None:
    assert dim_date.c.date_key.autoincrement is False


@pytest.mark.parametrize(
    ("column_name", "expected_type"),
    [
        ("date_key", Integer),
        ("calendar_date", Date),
        ("year", SmallInteger),
        ("month", SmallInteger),
        ("quarter", SmallInteger),
        ("half_year", SmallInteger),
        ("days_in_month", SmallInteger),
        ("is_leap_year", Boolean),
        ("month_name", String),
        ("month_abbreviation", String),
        ("quarter_label", String),
        ("year_month", String),
        ("year_quarter", String),
    ],
)
def test_column_types(
    column_name: str,
    expected_type: type,
) -> None:
    assert type(dim_date.c[column_name].type) is expected_type


@pytest.mark.parametrize(
    ("column_name", "expected_length"),
    [
        ("month_name", 9),
        ("month_abbreviation", 3),
        ("quarter_label", 2),
        ("year_month", 7),
        ("year_quarter", 7),
    ],
)
def test_string_column_lengths(
    column_name: str,
    expected_length: int,
) -> None:
    column_type = dim_date.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == expected_length


def test_unique_constraints() -> None:
    constraints = {
        tuple(constraint.columns.keys())
        for constraint in dim_date.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert constraints == {
        ("calendar_date",),
        ("year", "month"),
    }


def test_unique_constraint_names() -> None:
    names = {
        constraint.name
        for constraint in dim_date.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert names == {
        "uq_dim_date_calendar_date",
        "uq_dim_date_year_month",
    }


def test_check_constraint_count() -> None:
    constraints = [
        constraint
        for constraint in dim_date.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert len(constraints) == 16


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraint_exists(
    constraint_name: str,
) -> None:
    names = {
        constraint.name
        for constraint in dim_date.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_dim_date_{constraint_name}" in names


def test_total_constraint_count() -> None:
    assert len(dim_date.constraints) == 19


def test_no_foreign_keys() -> None:
    assert not dim_date.foreign_keys


def test_table_has_documentation() -> None:
    assert dim_date.comment is not None
    assert "monthly" in dim_date.comment.lower()


def test_postgresql_ddl_compiles() -> None:
    ddl = str(
        CreateTable(dim_date).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CREATE TABLE dim_date" in ddl
    assert "date_key INTEGER NOT NULL" in ddl
    assert "calendar_date DATE NOT NULL" in ddl
    assert "is_leap_year BOOLEAN NOT NULL" in ddl


def test_postgresql_ddl_has_no_serial_key() -> None:
    ddl = str(
        CreateTable(dim_date).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "SERIAL" not in ddl
    assert "IDENTITY" not in ddl


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraints_in_postgresql_ddl(
    constraint_name: str,
) -> None:
    ddl = str(
        CreateTable(dim_date).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert f"CONSTRAINT ck_dim_date_{constraint_name} CHECK" in ddl


def test_postgresql_primary_key_ddl() -> None:
    ddl = str(
        CreateTable(dim_date).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CONSTRAINT pk_dim_date PRIMARY KEY (date_key)" in ddl
