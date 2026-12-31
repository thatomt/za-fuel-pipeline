import pytest
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from za_fuel_pipeline.database.schema import dim_source, metadata

EXPECTED_COLUMNS = (
    "source_key",
    "dataset_id",
    "source_group",
    "provider",
    "provider_abbreviation",
    "country",
    "frequency",
    "dataset_year",
    "source_file",
    "source_url",
    "source_format",
    "source_sha256",
    "created_at",
)

EXPECTED_CHECKS = (
    "nonempty_dataset_id",
    "valid_source_group",
    "nonempty_provider",
    "nonempty_provider_abbreviation",
    "valid_country",
    "valid_frequency",
    "valid_dataset_year",
    "nonempty_source_file",
    "valid_source_url",
    "valid_source_format",
    "valid_source_sha256",
    "consistent_source_format",
)


def test_table_name() -> None:
    assert dim_source.name == "dim_source"


def test_shared_metadata() -> None:
    assert dim_source.metadata is metadata


def test_table_registration() -> None:
    assert metadata.tables["dim_source"] is dim_source


def test_column_order() -> None:
    assert tuple(dim_source.columns.keys()) == EXPECTED_COLUMNS


def test_column_count() -> None:
    assert len(dim_source.columns) == 13


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_columns_are_not_nullable(column_name: str) -> None:
    assert dim_source.c[column_name].nullable is False


@pytest.mark.parametrize(
    ("column_name", "expected_type"),
    [
        ("source_key", BigInteger),
        ("dataset_id", String),
        ("source_group", String),
        ("provider", String),
        ("provider_abbreviation", String),
        ("country", String),
        ("frequency", String),
        ("dataset_year", SmallInteger),
        ("source_file", String),
        ("source_url", Text),
        ("source_format", String),
        ("source_sha256", String),
        ("created_at", DateTime),
    ],
)
def test_column_types(
    column_name: str,
    expected_type: type,
) -> None:
    assert type(dim_source.c[column_name].type) is expected_type


@pytest.mark.parametrize(
    ("column_name", "expected_length"),
    [
        ("dataset_id", 150),
        ("source_group", 50),
        ("provider", 200),
        ("provider_abbreviation", 30),
        ("country", 100),
        ("frequency", 20),
        ("source_file", 255),
        ("source_format", 10),
        ("source_sha256", 64),
    ],
)
def test_string_lengths(
    column_name: str,
    expected_length: int,
) -> None:
    column_type = dim_source.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == expected_length


def test_primary_key() -> None:
    assert list(dim_source.primary_key.columns.keys()) == ["source_key"]


def test_primary_key_name() -> None:
    assert dim_source.primary_key.name == "pk_dim_source"


def test_identity_generation() -> None:
    identity = dim_source.c.source_key.identity

    assert identity is not None
    assert identity.always is True


def test_timestamp_has_timezone() -> None:
    column_type = dim_source.c.created_at.type

    assert isinstance(column_type, DateTime)
    assert column_type.timezone is True


def test_timestamp_has_server_default() -> None:
    assert dim_source.c.created_at.server_default is not None


def test_business_key_constraint() -> None:
    constraints = [
        constraint
        for constraint in dim_source.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert len(constraints) == 1

    assert tuple(constraints[0].columns.keys()) == (
        "dataset_id",
        "source_sha256",
    )

    assert constraints[0].name == "uq_dim_source_dataset_id_source_sha256"


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraint_exists(
    constraint_name: str,
) -> None:
    names = {
        constraint.name
        for constraint in dim_source.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_dim_source_{constraint_name}" in names


def test_check_constraint_count() -> None:
    constraints = [
        constraint
        for constraint in dim_source.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert len(constraints) == 12


def test_total_constraint_count() -> None:
    assert len(dim_source.constraints) == 14


def test_no_foreign_keys() -> None:
    assert not dim_source.foreign_keys


def test_table_documentation() -> None:
    assert dim_source.comment is not None
    assert "provenance" in dim_source.comment.lower()


@pytest.fixture
def postgresql_ddl() -> str:
    return str(
        CreateTable(dim_source).compile(
            dialect=postgresql.dialect(),
        )
    )


def test_postgresql_table_compilation(
    postgresql_ddl: str,
) -> None:
    assert "CREATE TABLE dim_source" in postgresql_ddl


def test_postgresql_identity_compilation(
    postgresql_ddl: str,
) -> None:
    assert "source_key BIGINT GENERATED ALWAYS AS IDENTITY" in postgresql_ddl


def test_postgresql_timestamp_compilation(
    postgresql_ddl: str,
) -> None:
    assert "TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in postgresql_ddl


def test_postgresql_business_key_compilation(
    postgresql_ddl: str,
) -> None:
    assert "UNIQUE (dataset_id, source_sha256)" in postgresql_ddl


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_postgresql_check_constraint_compilation(
    postgresql_ddl: str,
    constraint_name: str,
) -> None:
    assert f"CONSTRAINT ck_dim_source_{constraint_name} CHECK" in postgresql_ddl
