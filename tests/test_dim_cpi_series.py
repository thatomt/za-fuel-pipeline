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
    dim_cpi_series,
    metadata,
)

EXPECTED_COLUMNS = (
    "cpi_series_key",
    "series_id",
    "series_name",
    "series_group",
    "source_series_id",
    "source_category",
    "publication_code",
    "geography",
    "measurement_type",
    "index_base_period",
    "frequency",
    "index_unit",
)

EXPECTED_LENGTHS = {
    "series_id": 100,
    "series_name": 200,
    "series_group": 50,
    "source_series_id": 50,
    "source_category": 255,
    "publication_code": 20,
    "geography": 100,
    "measurement_type": 30,
    "index_base_period": 50,
    "frequency": 20,
    "index_unit": 30,
}

EXPECTED_CHECKS = (
    "nonempty_series_id",
    "nonempty_series_name",
    "valid_series_group",
    "nonempty_source_series_id",
    "nonempty_source_category",
    "valid_publication_code",
    "valid_geography",
    "valid_measurement_type",
    "nonempty_index_base_period",
    "valid_frequency",
    "valid_index_unit",
)

SOURCE_SELECTOR_COLUMNS = (
    "publication_code",
    "source_series_id",
    "source_category",
    "geography",
    "measurement_type",
    "index_base_period",
    "frequency",
)


def test_table_name() -> None:
    assert dim_cpi_series.name == "dim_cpi_series"


def test_shared_metadata() -> None:
    assert dim_cpi_series.metadata is metadata


def test_table_registration() -> None:
    assert metadata.tables["dim_cpi_series"] is dim_cpi_series


def test_column_count() -> None:
    assert len(dim_cpi_series.columns) == 12


def test_column_order() -> None:
    assert tuple(dim_cpi_series.columns.keys()) == EXPECTED_COLUMNS


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_columns_are_not_nullable(column_name: str) -> None:
    assert dim_cpi_series.c[column_name].nullable is False


def test_primary_key_type() -> None:
    assert type(dim_cpi_series.c.cpi_series_key.type) is Integer


def test_primary_key_columns() -> None:
    assert list(dim_cpi_series.primary_key.columns.keys()) == ["cpi_series_key"]


def test_primary_key_name() -> None:
    assert dim_cpi_series.primary_key.name == "pk_dim_cpi_series"


def test_identity_generation() -> None:
    identity = dim_cpi_series.c.cpi_series_key.identity

    assert identity is not None
    assert identity.always is True


@pytest.mark.parametrize(
    ("column_name", "expected_length"),
    EXPECTED_LENGTHS.items(),
)
def test_string_column_definitions(
    column_name: str,
    expected_length: int,
) -> None:
    column_type = dim_cpi_series.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == expected_length


def test_unique_constraints() -> None:
    constraints = {
        tuple(constraint.columns.keys())
        for constraint in dim_cpi_series.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert constraints == {
        ("series_id",),
        SOURCE_SELECTOR_COLUMNS,
    }


def test_unique_constraint_names() -> None:
    names = {
        constraint.name
        for constraint in dim_cpi_series.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert names == {
        "uq_dim_cpi_series_series_id",
        "uq_dim_cpi_series_source_selector",
    }


def test_source_id_is_not_individually_unique() -> None:
    constraints = {
        tuple(constraint.columns.keys())
        for constraint in dim_cpi_series.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert ("source_series_id",) not in constraints


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraint_exists(
    constraint_name: str,
) -> None:
    names = {
        constraint.name
        for constraint in dim_cpi_series.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_dim_cpi_series_{constraint_name}" in names


def test_check_constraint_count() -> None:
    constraints = [
        constraint
        for constraint in dim_cpi_series.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert len(constraints) == 11


def test_total_constraint_count() -> None:
    assert len(dim_cpi_series.constraints) == 14


def test_no_foreign_keys() -> None:
    assert not dim_cpi_series.foreign_keys


def test_table_documentation() -> None:
    assert dim_cpi_series.comment is not None
    assert "Statistics South Africa" in dim_cpi_series.comment


@pytest.fixture
def postgresql_ddl() -> str:
    return str(
        CreateTable(dim_cpi_series).compile(
            dialect=postgresql.dialect(),
        )
    )


def test_postgresql_table_compilation(
    postgresql_ddl: str,
) -> None:
    assert "CREATE TABLE dim_cpi_series" in postgresql_ddl


def test_postgresql_identity_compilation(
    postgresql_ddl: str,
) -> None:
    assert "cpi_series_key INTEGER GENERATED ALWAYS AS IDENTITY" in postgresql_ddl


def test_postgresql_primary_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "PRIMARY KEY (cpi_series_key)" in postgresql_ddl


def test_postgresql_business_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "UNIQUE (series_id)" in postgresql_ddl


def test_postgresql_source_selector_compilation(
    postgresql_ddl: str,
) -> None:
    expected = "UNIQUE (" + ", ".join(SOURCE_SELECTOR_COLUMNS) + ")"

    assert expected in postgresql_ddl


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_postgresql_check_constraint_compilation(
    postgresql_ddl: str,
    constraint_name: str,
) -> None:
    assert f"CONSTRAINT ck_dim_cpi_series_{constraint_name} CHECK" in postgresql_ddl
