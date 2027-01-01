import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.schema import CreateIndex, CreateTable

from za_fuel_pipeline.database.schema import (
    fact_fuel_prices,
    metadata,
)

EXPECTED_COLUMNS = (
    "fuel_price_key",
    "date_key",
    "fuel_series_key",
    "source_key",
    "raw_price",
    "price_cents_per_litre",
    "price_zar_per_litre",
    "is_missing",
    "source_region",
    "source_product",
    "source_page",
    "source_table",
    "source_rows",
    "source_column",
    "created_at",
    "updated_at",
)

NULLABLE_COLUMNS = {
    "raw_price",
    "price_cents_per_litre",
    "price_zar_per_litre",
}

EXPECTED_CHECKS = (
    "consistent_missing_price",
    "positive_cents_price",
    "positive_zar_price",
    "consistent_price_conversion",
    "nonempty_raw_price",
    "nonempty_source_region",
    "nonempty_source_product",
    "valid_source_page",
    "valid_source_table",
    "valid_source_rows",
    "valid_source_column",
    "consistent_timestamps",
)

EXPECTED_FOREIGN_KEYS = {
    "date_key": "dim_date.date_key",
    "fuel_series_key": "dim_fuel_series.fuel_series_key",
    "source_key": "dim_source.source_key",
}


def test_table_name() -> None:
    assert fact_fuel_prices.name == "fact_fuel_prices"


def test_shared_metadata() -> None:
    assert fact_fuel_prices.metadata is metadata


def test_table_registration() -> None:
    assert metadata.tables["fact_fuel_prices"] is fact_fuel_prices


def test_column_count() -> None:
    assert len(fact_fuel_prices.columns) == 16


def test_column_order() -> None:
    assert tuple(fact_fuel_prices.columns.keys()) == EXPECTED_COLUMNS


@pytest.mark.parametrize("column_name", EXPECTED_COLUMNS)
def test_column_nullability(column_name: str) -> None:
    expected = column_name in NULLABLE_COLUMNS

    assert fact_fuel_prices.c[column_name].nullable is expected


@pytest.mark.parametrize(
    ("column_name", "expected_type"),
    [
        ("fuel_price_key", BigInteger),
        ("date_key", Integer),
        ("fuel_series_key", Integer),
        ("source_key", BigInteger),
        ("raw_price", Text),
        ("is_missing", Boolean),
        ("source_page", Integer),
        ("source_table", Integer),
        ("source_column", SmallInteger),
    ],
)
def test_column_types(
    column_name: str,
    expected_type: type,
) -> None:
    assert type(fact_fuel_prices.c[column_name].type) is expected_type


@pytest.mark.parametrize(
    ("column_name", "expected_length"),
    [
        ("source_region", 50),
        ("source_product", 200),
    ],
)
def test_string_column_lengths(
    column_name: str,
    expected_length: int,
) -> None:
    column_type = fact_fuel_prices.c[column_name].type

    assert isinstance(column_type, String)
    assert column_type.length == expected_length


@pytest.mark.parametrize(
    ("column_name", "precision", "scale"),
    [
        ("price_cents_per_litre", 12, 3),
        ("price_zar_per_litre", 12, 5),
    ],
)
def test_monetary_precision(
    column_name: str,
    precision: int,
    scale: int,
) -> None:
    column_type = fact_fuel_prices.c[column_name].type

    assert isinstance(column_type, Numeric)
    assert column_type.precision == precision
    assert column_type.scale == scale
    assert column_type.asdecimal is True


def test_source_rows_array_type() -> None:
    column_type = fact_fuel_prices.c.source_rows.type

    assert isinstance(column_type, ARRAY)
    assert isinstance(column_type.item_type, Integer)


@pytest.mark.parametrize(
    "column_name",
    ["created_at", "updated_at"],
)
def test_timezone_aware_timestamps(column_name: str) -> None:
    column = fact_fuel_prices.c[column_name]

    assert isinstance(column.type, DateTime)
    assert column.type.timezone is True
    assert column.server_default is not None


def test_updated_at_onupdate() -> None:
    assert fact_fuel_prices.c.updated_at.onupdate is not None


def test_primary_key() -> None:
    assert list(fact_fuel_prices.primary_key.columns.keys()) == ["fuel_price_key"]


def test_primary_key_name() -> None:
    assert fact_fuel_prices.primary_key.name == "pk_fact_fuel_prices"


def test_primary_key_identity() -> None:
    identity = fact_fuel_prices.c.fuel_price_key.identity

    assert identity is not None
    assert identity.always is True


def test_unique_business_key() -> None:
    constraints = {
        tuple(constraint.columns.keys())
        for constraint in fact_fuel_prices.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert constraints == {("date_key", "fuel_series_key")}


def test_foreign_key_count() -> None:
    assert len(fact_fuel_prices.foreign_keys) == 3


@pytest.mark.parametrize(
    ("column_name", "target"),
    EXPECTED_FOREIGN_KEYS.items(),
)
def test_foreign_key_targets(
    column_name: str,
    target: str,
) -> None:
    keys = list(fact_fuel_prices.c[column_name].foreign_keys)

    assert len(keys) == 1
    assert keys[0].target_fullname == target
    assert keys[0].ondelete == "RESTRICT"


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_check_constraint_exists(
    constraint_name: str,
) -> None:
    names = {
        constraint.name
        for constraint in fact_fuel_prices.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_fact_fuel_prices_{constraint_name}" in names


def test_check_constraint_count() -> None:
    checks = [
        constraint
        for constraint in fact_fuel_prices.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert len(checks) == 12


def test_total_constraint_count() -> None:
    assert len(fact_fuel_prices.constraints) == 17


def test_index_definitions() -> None:
    indexes = {
        index.name: tuple(index.columns.keys()) for index in fact_fuel_prices.indexes
    }

    assert indexes == {
        "ix_fact_fuel_prices_series_date": (
            "fuel_series_key",
            "date_key",
        ),
        "ix_fact_fuel_prices_source_key": ("source_key",),
    }


def test_table_documentation() -> None:
    assert fact_fuel_prices.comment is not None
    assert "provenance" in fact_fuel_prices.comment


@pytest.fixture
def ddl() -> str:
    return str(
        CreateTable(fact_fuel_prices).compile(
            dialect=postgresql.dialect(),
        )
    )


@pytest.mark.parametrize(
    "expected",
    [
        "CREATE TABLE fact_fuel_prices",
        "BIGINT GENERATED ALWAYS AS IDENTITY",
        "NUMERIC(12, 3)",
        "NUMERIC(12, 5)",
        "source_rows INTEGER[]",
        "TIMESTAMP WITH TIME ZONE",
        "PRIMARY KEY (fuel_price_key)",
        "UNIQUE (date_key, fuel_series_key)",
        "REFERENCES dim_date (date_key)",
        "REFERENCES dim_fuel_series (fuel_series_key)",
        "REFERENCES dim_source (source_key)",
        "ON DELETE RESTRICT",
    ],
)
def test_postgresql_ddl(
    ddl: str,
    expected: str,
) -> None:
    assert expected in ddl


@pytest.mark.parametrize("constraint_name", EXPECTED_CHECKS)
def test_postgresql_check_compilation(
    ddl: str,
    constraint_name: str,
) -> None:
    assert f"CONSTRAINT ck_fact_fuel_prices_{constraint_name} CHECK" in ddl


def test_postgresql_index_compilation() -> None:
    statements = {
        str(
            CreateIndex(index).compile(
                dialect=postgresql.dialect(),
            )
        )
        for index in fact_fuel_prices.indexes
    }

    assert statements == {
        (
            "CREATE INDEX ix_fact_fuel_prices_series_date "
            "ON fact_fuel_prices (fuel_series_key, date_key)"
        ),
        (
            "CREATE INDEX ix_fact_fuel_prices_source_key "
            "ON fact_fuel_prices (source_key)"
        ),
    }
