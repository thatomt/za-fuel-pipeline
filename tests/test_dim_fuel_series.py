import pytest
from sqlalchemy import (
    CheckConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from za_fuel_pipeline.database.schema import (
    dim_fuel_series,
    metadata,
)

EXPECTED_COLUMNS = (
    "fuel_series_key",
    "series_id",
    "series_name",
    "fuel_type",
    "fuel_grade",
    "region",
    "price_basis",
    "currency",
    "price_unit",
    "frequency",
)

EXPECTED_CHECKS = (
    "nonempty_series_id",
    "nonempty_series_name",
    "valid_fuel_type",
    "nonempty_fuel_grade",
    "valid_region",
    "valid_price_basis",
    "valid_currency",
    "valid_price_unit",
    "valid_frequency",
    "consistent_fuel_grade",
    "consistent_price_basis",
)


def test_table_name() -> None:
    assert dim_fuel_series.name == "dim_fuel_series"


def test_shared_metadata() -> None:
    assert dim_fuel_series.metadata is metadata


def test_table_registration() -> None:
    assert metadata.tables["dim_fuel_series"] is dim_fuel_series


def test_column_count() -> None:
    assert len(dim_fuel_series.columns) == 10


def test_column_order() -> None:
    assert tuple(dim_fuel_series.columns.keys()) == EXPECTED_COLUMNS


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_columns_are_not_nullable(column_name: str) -> None:
    assert dim_fuel_series.c[column_name].nullable is False


def test_primary_key_type() -> None:
    assert type(dim_fuel_series.c.fuel_series_key.type) is Integer


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS[1:])
def test_string_column_types(column_name: str) -> None:
    assert type(dim_fuel_series.c[column_name].type) is String


@pytest.mark.parametrize(
    ("column_name", "expected_length"),
    [
        ("series_id", 100),
        ("series_name", 150),
        ("fuel_type", 20),
        ("fuel_grade", 30),
        ("region", 20),
        ("price_basis", 20),
        ("currency", 3),
        ("price_unit", 20),
        ("frequency", 20),
    ],
)
def test_string_column_lengths(
    column_name: str,
    expected_length: int,
) -> None:
    column_type = dim_fuel_series.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == expected_length


def test_primary_key_columns() -> None:
    assert list(dim_fuel_series.primary_key.columns.keys()) == ["fuel_series_key"]


def test_primary_key_name() -> None:
    assert dim_fuel_series.primary_key.name == "pk_dim_fuel_series"


def test_identity_generation() -> None:
    identity = dim_fuel_series.c.fuel_series_key.identity

    assert identity is not None
    assert identity.always is True


def test_unique_constraints() -> None:
    constraints = {
        tuple(constraint.columns.keys())
        for constraint in dim_fuel_series.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert constraints == {
        ("series_id",),
        (
            "fuel_type",
            "fuel_grade",
            "region",
            "price_basis",
        ),
    }


def test_unique_constraint_names() -> None:
    names = {
        constraint.name
        for constraint in dim_fuel_series.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert names == {
        "uq_dim_fuel_series_series_id",
        "uq_dim_fuel_series_fuel_type_fuel_grade_region_price_basis",
    }


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraint_exists(
    constraint_name: str,
) -> None:
    names = {
        constraint.name
        for constraint in dim_fuel_series.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_dim_fuel_series_{constraint_name}" in names


def test_check_constraint_count() -> None:
    constraints = [
        constraint
        for constraint in dim_fuel_series.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert len(constraints) == 11


def test_total_constraint_count() -> None:
    assert len(dim_fuel_series.constraints) == 14


def test_no_foreign_keys() -> None:
    assert not dim_fuel_series.foreign_keys


def test_table_documentation() -> None:
    assert dim_fuel_series.comment is not None
    assert "fuel series" in dim_fuel_series.comment.lower()


@pytest.fixture
def postgresql_ddl() -> str:
    return str(
        CreateTable(dim_fuel_series).compile(
            dialect=postgresql.dialect(),
        )
    )


def test_postgresql_table_compilation(
    postgresql_ddl: str,
) -> None:
    assert "CREATE TABLE dim_fuel_series" in postgresql_ddl


def test_postgresql_identity_compilation(
    postgresql_ddl: str,
) -> None:
    assert "fuel_series_key INTEGER GENERATED ALWAYS AS IDENTITY" in postgresql_ddl


def test_postgresql_primary_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "PRIMARY KEY (fuel_series_key)" in postgresql_ddl


def test_postgresql_business_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "UNIQUE (series_id)" in postgresql_ddl


def test_postgresql_classification_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "UNIQUE (fuel_type, fuel_grade, region, price_basis)" in postgresql_ddl


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_postgresql_check_constraint_compilation(
    postgresql_ddl: str,
    constraint_name: str,
) -> None:
    assert f"CONSTRAINT ck_dim_fuel_series_{constraint_name} CHECK" in postgresql_ddl
