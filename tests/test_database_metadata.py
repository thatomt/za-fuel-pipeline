import pytest
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.schema import CreateIndex, CreateTable

from za_fuel_pipeline.database.schema import (
    NAMING_CONVENTION,
    metadata,
)


@pytest.fixture
def isolated_metadata() -> MetaData:
    """Provide independent metadata for each test."""

    return MetaData(naming_convention=NAMING_CONVENTION)


# Shared metadata configuration


def test_metadata_is_sqlalchemy_metadata() -> None:
    assert isinstance(metadata, MetaData)


def test_metadata_uses_expected_naming_convention() -> None:
    assert metadata.naming_convention == NAMING_CONVENTION


def test_naming_convention_contains_required_keys() -> None:
    assert set(NAMING_CONVENTION) == {
        "pk",
        "fk",
        "uq",
        "ck",
        "ix",
    }


@pytest.mark.parametrize(
    ("key", "prefix"),
    [
        ("pk", "pk_"),
        ("fk", "fk_"),
        ("uq", "uq_"),
        ("ck", "ck_"),
        ("ix", "ix_"),
    ],
)
def test_naming_convention_prefixes(
    key: str,
    prefix: str,
) -> None:
    assert NAMING_CONVENTION[key].startswith(prefix)


def test_metadata_is_shared_instance() -> None:
    from za_fuel_pipeline.database.schema.metadata import (
        metadata as module_metadata,
    )

    assert metadata is module_metadata


def test_metadata_has_no_explicit_schema() -> None:
    assert metadata.schema is None


def test_isolated_metadata_is_independent(
    isolated_metadata: MetaData,
) -> None:
    assert isolated_metadata is not metadata


# Primary key naming


def test_single_column_primary_key_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "dim_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
    )

    assert table.primary_key.name == "pk_dim_example"


def test_composite_primary_key_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("date_key", Integer, primary_key=True),
        Column("series_key", Integer, primary_key=True),
    )

    assert table.primary_key.name == "pk_fact_example"


# Unique constraint naming


def test_single_column_unique_constraint_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "dim_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
        Column("series_id", String(100), unique=True),
    )

    constraints = [
        constraint
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert len(constraints) == 1
    assert constraints[0].name == "uq_dim_example_series_id"


def test_composite_unique_constraint_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
        Column("date_key", Integer),
        Column("series_key", Integer),
        UniqueConstraint("date_key", "series_key"),
    )

    constraints = [
        constraint
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert len(constraints) == 1
    assert constraints[0].name == "uq_fact_example_date_key_series_key"


def test_explicit_unique_constraint_name_is_preserved(
    isolated_metadata: MetaData,
) -> None:
    constraint = UniqueConstraint(
        "series_id",
        name="custom_series_unique",
    )

    Table(
        "dim_example",
        isolated_metadata,
        Column("series_id", String(100)),
        constraint,
    )

    assert constraint.name == "custom_series_unique"


# Check constraint naming


def test_check_constraint_name(
    isolated_metadata: MetaData,
) -> None:
    constraint = CheckConstraint(
        "month BETWEEN 1 AND 12",
        name="valid_month",
    )

    Table(
        "dim_date",
        isolated_metadata,
        Column("month", Integer),
        constraint,
    )

    assert constraint.name == "ck_dim_date_valid_month"


def test_multiple_check_constraint_names(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "dim_date",
        isolated_metadata,
        Column("month", Integer),
        Column("quarter", Integer),
        CheckConstraint(
            "month BETWEEN 1 AND 12",
            name="valid_month",
        ),
        CheckConstraint(
            "quarter BETWEEN 1 AND 4",
            name="valid_quarter",
        ),
    )

    names = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert names == {
        "ck_dim_date_valid_month",
        "ck_dim_date_valid_quarter",
    }


def test_unnamed_check_constraint_is_rejected(
    isolated_metadata: MetaData,
) -> None:
    with pytest.raises(
        InvalidRequestError,
        match="explicitly named",
    ):
        Table(
            "dim_example",
            isolated_metadata,
            Column("value", Integer),
            CheckConstraint("value > 0"),
        )


# Foreign key naming


def test_single_column_foreign_key_name(
    isolated_metadata: MetaData,
) -> None:
    Table(
        "dim_date",
        isolated_metadata,
        Column("date_key", Integer, primary_key=True),
    )

    table = Table(
        "fact_example",
        isolated_metadata,
        Column(
            "date_key",
            Integer,
            ForeignKey("dim_date.date_key"),
        ),
    )

    constraints = list(table.foreign_key_constraints)

    assert len(constraints) == 1
    assert constraints[0].name == "fk_fact_example_date_key_dim_date"


def test_composite_foreign_key_name(
    isolated_metadata: MetaData,
) -> None:
    Table(
        "dim_example",
        isolated_metadata,
        Column("year", Integer, primary_key=True),
        Column("month", Integer, primary_key=True),
    )

    constraint = ForeignKeyConstraint(
        ["year", "month"],
        ["dim_example.year", "dim_example.month"],
    )

    Table(
        "fact_example",
        isolated_metadata,
        Column("year", Integer),
        Column("month", Integer),
        constraint,
    )

    assert constraint.name == "fk_fact_example_year_month_dim_example"


# Index naming


def test_single_column_index_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("date_key", Integer, index=True),
    )

    indexes = list(table.indexes)

    assert len(indexes) == 1
    assert indexes[0].name == "ix_fact_example_date_key"


def test_composite_index_name(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("date_key", Integer),
        Column("series_key", Integer),
    )

    index = Index(
        None,
        table.c.date_key,
        table.c.series_key,
    )

    assert index.name == "ix_fact_example_date_key_series_key"


def test_explicit_index_name_is_preserved(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("date_key", Integer),
    )

    index = Index(
        "custom_date_index",
        table.c.date_key,
    )

    assert index.name == "custom_date_index"


# PostgreSQL DDL compilation


def test_postgresql_create_table_compilation(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "dim_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String(100), unique=True),
        Column("month", Integer, nullable=False),
        CheckConstraint(
            "month BETWEEN 1 AND 12",
            name="valid_month",
        ),
    )

    ddl = str(
        CreateTable(table).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "CREATE TABLE dim_example" in ddl
    assert "CONSTRAINT pk_dim_example PRIMARY KEY" in ddl
    assert "CONSTRAINT uq_dim_example_name UNIQUE" in ddl
    assert "CONSTRAINT ck_dim_example_valid_month CHECK" in ddl


def test_postgresql_foreign_key_compilation(
    isolated_metadata: MetaData,
) -> None:
    Table(
        "dim_date",
        isolated_metadata,
        Column("date_key", Integer, primary_key=True),
    )

    table = Table(
        "fact_example",
        isolated_metadata,
        Column(
            "date_key",
            Integer,
            ForeignKey("dim_date.date_key"),
        ),
    )

    ddl = str(
        CreateTable(table).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert "fk_fact_example_date_key_dim_date" in ddl
    assert "REFERENCES dim_date (date_key)" in ddl


def test_postgresql_index_compilation(
    isolated_metadata: MetaData,
) -> None:
    table = Table(
        "fact_example",
        isolated_metadata,
        Column("date_key", Integer),
    )

    index = Index(None, table.c.date_key)

    ddl = str(
        CreateIndex(index).compile(
            dialect=postgresql.dialect(),
        )
    )

    assert ("CREATE INDEX ix_fact_example_date_key ON fact_example (date_key)") in ddl


# Metadata isolation


def test_temporary_tables_do_not_modify_shared_metadata(
    isolated_metadata: MetaData,
) -> None:
    before = set(metadata.tables)

    Table(
        "temporary_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
    )

    assert "temporary_example" in isolated_metadata.tables
    assert set(metadata.tables) == before


def test_metadata_tracks_multiple_tables(
    isolated_metadata: MetaData,
) -> None:
    Table(
        "dim_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
    )

    Table(
        "fact_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
    )

    assert set(isolated_metadata.tables) == {
        "dim_example",
        "fact_example",
    }


def test_metadata_sorts_tables_by_dependencies(
    isolated_metadata: MetaData,
) -> None:
    Table(
        "fact_example",
        isolated_metadata,
        Column(
            "dimension_id",
            Integer,
            ForeignKey("dim_example.id"),
        ),
    )

    Table(
        "dim_example",
        isolated_metadata,
        Column("id", Integer, primary_key=True),
    )

    names = [table.name for table in isolated_metadata.sorted_tables]

    assert names == [
        "dim_example",
        "fact_example",
    ]
