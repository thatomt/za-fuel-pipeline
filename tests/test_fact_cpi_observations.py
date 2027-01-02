import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from za_fuel_pipeline.database.schema import (
    fact_cpi_observations,
    metadata,
)

TABLE = fact_cpi_observations

EXPECTED_COLUMNS = (
    "cpi_observation_key",
    "date_key",
    "cpi_series_key",
    "source_key",
    "raw_index_value",
    "index_value",
    "mom_inflation_pct",
    "yoy_inflation_pct",
    "is_missing",
    "source_description",
    "source_detail",
    "source_start_period",
    "source_workbook",
    "source_worksheet",
    "source_row",
    "source_period_header",
    "created_at",
    "updated_at",
)

NULLABLE_COLUMNS = {
    "raw_index_value",
    "index_value",
    "mom_inflation_pct",
    "yoy_inflation_pct",
    "source_description",
    "source_detail",
}

CHECK_NAMES = (
    "consistent_missing_observation",
    "positive_index_value",
    "valid_mom_inflation",
    "valid_yoy_inflation",
    "nonempty_raw_index_value",
    "nonempty_source_start_period",
    "nonempty_source_workbook",
    "nonempty_source_worksheet",
    "valid_source_row",
    "valid_source_period_header",
    "consistent_source_period",
    "consistent_timestamps",
)


def get_check(name: str) -> CheckConstraint:
    """Retrieve a named CPI check constraint."""

    full_name = f"ck_fact_cpi_observations_{name}"

    return next(
        constraint
        for constraint in TABLE.constraints
        if isinstance(constraint, CheckConstraint) and constraint.name == full_name
    )


def test_table_name() -> None:
    assert TABLE.name == "fact_cpi_observations"


def test_shared_metadata() -> None:
    assert TABLE.metadata is metadata
    assert metadata.tables[TABLE.name] is TABLE


def test_complete_warehouse_metadata() -> None:
    assert set(metadata.tables) == {
        "dim_date",
        "dim_source",
        "dim_fuel_series",
        "dim_cpi_series",
        "fact_fuel_prices",
        "fact_cpi_observations",
    }


def test_column_count() -> None:
    assert len(TABLE.columns) == 18


def test_column_order() -> None:
    assert tuple(TABLE.columns.keys()) == EXPECTED_COLUMNS


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_column_nullability(column_name: str) -> None:
    assert TABLE.c[column_name].nullable == (column_name in NULLABLE_COLUMNS)


@pytest.mark.parametrize(
    ("column_name", "expected_type"),
    [
        ("cpi_observation_key", BigInteger),
        ("date_key", Integer),
        ("cpi_series_key", Integer),
        ("source_key", BigInteger),
        ("raw_index_value", Text),
        ("index_value", Numeric),
        ("mom_inflation_pct", Numeric),
        ("yoy_inflation_pct", Numeric),
        ("is_missing", Boolean),
        ("source_description", Text),
        ("source_detail", Text),
        ("source_start_period", String),
        ("source_workbook", String),
        ("source_worksheet", String),
        ("source_row", Integer),
        ("source_period_header", String),
        ("created_at", DateTime),
        ("updated_at", DateTime),
    ],
)
def test_column_types(
    column_name: str,
    expected_type: type,
) -> None:
    assert isinstance(
        TABLE.c[column_name].type,
        expected_type,
    )


@pytest.mark.parametrize(
    ("column_name", "precision", "scale"),
    [
        ("index_value", 18, 6),
        ("mom_inflation_pct", 24, 10),
        ("yoy_inflation_pct", 24, 10),
    ],
)
def test_numeric_precision(
    column_name: str,
    precision: int,
    scale: int,
) -> None:
    column_type = TABLE.c[column_name].type

    assert isinstance(column_type, Numeric)
    assert column_type.precision == precision
    assert column_type.scale == scale
    assert column_type.asdecimal


@pytest.mark.parametrize(
    ("column_name", "length"),
    [
        ("source_start_period", 20),
        ("source_workbook", 255),
        ("source_worksheet", 100),
        ("source_period_header", 8),
    ],
)
def test_string_lengths(
    column_name: str,
    length: int,
) -> None:
    column_type = TABLE.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == length


def test_primary_key() -> None:
    assert list(TABLE.primary_key.columns.keys()) == ["cpi_observation_key"]

    assert TABLE.primary_key.name == ("pk_fact_cpi_observations")


def test_identity_configuration() -> None:
    identity = TABLE.c.cpi_observation_key.identity

    assert identity is not None
    assert identity.always is True


@pytest.mark.parametrize(
    ("column_name", "target"),
    [
        ("date_key", "dim_date.date_key"),
        (
            "cpi_series_key",
            "dim_cpi_series.cpi_series_key",
        ),
        ("source_key", "dim_source.source_key"),
    ],
)
def test_foreign_keys(
    column_name: str,
    target: str,
) -> None:
    foreign_keys = list(TABLE.c[column_name].foreign_keys)

    assert len(foreign_keys) == 1
    assert foreign_keys[0].target_fullname == target
    assert foreign_keys[0].ondelete == "RESTRICT"


def test_foreign_key_count() -> None:
    assert len(TABLE.foreign_keys) == 3


def test_unique_business_key() -> None:
    constraints = [
        constraint
        for constraint in TABLE.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert len(constraints) == 1

    assert list(constraints[0].columns.keys()) == [
        "date_key",
        "cpi_series_key",
    ]


def test_total_constraints() -> None:
    assert len(TABLE.constraints) == 17


def test_check_constraint_count() -> None:
    assert (
        sum(isinstance(constraint, CheckConstraint) for constraint in TABLE.constraints)
        == 12
    )


@pytest.mark.parametrize("name", CHECK_NAMES)
def test_named_check_constraints(name: str) -> None:
    assert get_check(name) is not None


@pytest.mark.parametrize(
    "column_name",
    [
        "raw_index_value",
        "index_value",
        "mom_inflation_pct",
        "yoy_inflation_pct",
    ],
)
def test_missing_observation_constraint(
    column_name: str,
) -> None:
    sql = str(get_check("consistent_missing_observation").sqltext)

    assert f"{column_name} IS NULL" in sql


def test_available_observation_constraint() -> None:
    sql = str(get_check("consistent_missing_observation").sqltext)

    assert "NOT is_missing" in sql
    assert "raw_index_value IS NOT NULL" in sql
    assert "index_value IS NOT NULL" in sql


def test_positive_index_constraint() -> None:
    sql = str(get_check("positive_index_value").sqltext)

    assert "index_value > 0" in sql
    assert "'NaN'::numeric" in sql


@pytest.mark.parametrize(
    ("constraint_name", "column_name"),
    [
        (
            "valid_mom_inflation",
            "mom_inflation_pct",
        ),
        (
            "valid_yoy_inflation",
            "yoy_inflation_pct",
        ),
    ],
)
def test_inflation_constraints(
    constraint_name: str,
    column_name: str,
) -> None:
    sql = str(get_check(constraint_name).sqltext)

    assert f"{column_name} IS NULL" in sql
    assert f"{column_name} > -100" in sql
    assert "'NaN'::numeric" in sql


def test_source_row_constraint() -> None:
    sql = str(get_check("valid_source_row").sqltext)

    assert "source_row >= 2" in sql


def test_source_period_header_constraint() -> None:
    sql = str(get_check("valid_source_period_header").sqltext)

    assert "^MO" in sql
    assert "0[1-9]" in sql
    assert "1[0-2]" in sql


def test_source_period_consistency() -> None:
    sql = str(get_check("consistent_source_period").sqltext)

    assert "source_period_header" in sql
    assert "date_key" in sql
    assert "lpad" in sql


@pytest.mark.parametrize(
    "column_name",
    ["created_at", "updated_at"],
)
def test_timestamp_configuration(
    column_name: str,
) -> None:
    column = TABLE.c[column_name]

    assert isinstance(column.type, DateTime)
    assert column.type.timezone
    assert column.server_default is not None
    assert not column.nullable


def test_updated_at_onupdate() -> None:
    assert TABLE.c.updated_at.onupdate is not None


def test_created_at_has_no_onupdate() -> None:
    assert TABLE.c.created_at.onupdate is None


def test_timestamp_consistency() -> None:
    sql = str(get_check("consistent_timestamps").sqltext)

    assert "updated_at >= created_at" in sql


def test_index_count() -> None:
    assert len(TABLE.indexes) == 2


@pytest.mark.parametrize(
    ("index_name", "columns"),
    [
        (
            "ix_fact_cpi_observations_series_date",
            ["cpi_series_key", "date_key"],
        ),
        (
            "ix_fact_cpi_observations_source_key",
            ["source_key"],
        ),
    ],
)
def test_index_definitions(
    index_name: str,
    columns: list[str],
) -> None:
    index = next(index for index in TABLE.indexes if index.name == index_name)

    assert list(index.columns.keys()) == columns
    assert not index.unique


def test_postgresql_table_compilation() -> None:
    ddl = str(CreateTable(TABLE).compile(dialect=postgresql.dialect()))

    assert "CREATE TABLE fact_cpi_observations" in ddl
    assert "BIGINT GENERATED ALWAYS AS IDENTITY" in ddl
    assert "NUMERIC(18, 6)" in ddl
    assert "NUMERIC(24, 10)" in ddl
    assert "TIMESTAMP WITH TIME ZONE" in ddl
    assert "ON DELETE RESTRICT" in ddl


def test_postgresql_index_compilation() -> None:
    for index in TABLE.indexes:
        ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))

        assert "CREATE INDEX" in ddl
        assert "fact_cpi_observations" in ddl


def test_table_comment() -> None:
    assert TABLE.comment is not None
    assert "CPI" in TABLE.comment
