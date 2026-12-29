from dataclasses import FrozenInstanceError, replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import QueuePool

from za_fuel_pipeline.database.config import DatabaseConfig
from za_fuel_pipeline.database.connection import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_RECYCLE,
    DEFAULT_POOL_SIZE,
    DEFAULT_POOL_TIMEOUT,
    ConnectionOptions,
    DatabaseHealth,
    check_database_health,
    create_database_engine,
    database_connection,
    database_transaction,
)

MODULE = "za_fuel_pipeline.database.connection"


@pytest.fixture
def database_config() -> DatabaseConfig:
    """Return synthetic database credentials."""

    return DatabaseConfig(
        host="127.0.0.1",
        port=5433,
        database="test_database",
        username="test_user",
        password="synthetic_password",
    )


@pytest.fixture
def connection_options() -> ConnectionOptions:
    """Return default connection options."""

    return ConnectionOptions()


@pytest.fixture
def mock_engine() -> MagicMock:
    """Return a mocked SQLAlchemy engine."""

    return MagicMock(spec=Engine)


@pytest.fixture
def mock_connection() -> MagicMock:
    """Return a mocked SQLAlchemy connection."""

    return MagicMock(spec=Connection)


@pytest.fixture
def health_result() -> dict[str, str]:
    """Return synthetic PostgreSQL health information."""

    return {
        "database": "test_database",
        "username": "test_user",
        "schema": "public",
        "server_version": "17.12",
    }


# ---------------------------------------------------------
# Connection option defaults
# ---------------------------------------------------------


def test_default_pool_size() -> None:
    assert DEFAULT_POOL_SIZE == 5


def test_default_max_overflow() -> None:
    assert DEFAULT_MAX_OVERFLOW == 10


def test_default_pool_timeout() -> None:
    assert DEFAULT_POOL_TIMEOUT == 30


def test_default_pool_recycle() -> None:
    assert DEFAULT_POOL_RECYCLE == 1800


def test_default_connect_timeout() -> None:
    assert DEFAULT_CONNECT_TIMEOUT == 10


def test_default_connection_options() -> None:
    options = ConnectionOptions()

    assert options.pool_size == 5
    assert options.max_overflow == 10
    assert options.pool_timeout == 30
    assert options.pool_recycle == 1800
    assert options.connect_timeout == 10


def test_custom_connection_options() -> None:
    options = ConnectionOptions(
        pool_size=3,
        max_overflow=2,
        pool_timeout=15,
        pool_recycle=600,
        connect_timeout=5,
    )

    assert options.pool_size == 3
    assert options.max_overflow == 2
    assert options.pool_timeout == 15
    assert options.pool_recycle == 600
    assert options.connect_timeout == 5


def test_connection_options_are_immutable(
    connection_options: ConnectionOptions,
) -> None:
    with pytest.raises(FrozenInstanceError):
        connection_options.pool_size = 10  # noqa: B010


# ---------------------------------------------------------
# Connection option validation
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "field_name",
    [
        "pool_size",
        "pool_timeout",
        "pool_recycle",
        "connect_timeout",
    ],
)
@pytest.mark.parametrize(
    "invalid_value",
    [0, -1, -100, True, False, "5", 5.5, None],
)
def test_invalid_positive_connection_options(
    connection_options: ConnectionOptions,
    field_name: str,
    invalid_value: Any,
) -> None:
    overrides: dict[str, Any] = {
        field_name: invalid_value,
    }

    with pytest.raises(
        ValueError,
        match=f"{field_name} must be a positive integer",
    ):
        replace(
            connection_options,
            **overrides,
        )


@pytest.mark.parametrize(
    "field_name",
    [
        "pool_size",
        "pool_timeout",
        "pool_recycle",
        "connect_timeout",
    ],
)
def test_minimum_positive_connection_options(
    connection_options: ConnectionOptions,
    field_name: str,
) -> None:
    overrides: dict[str, Any] = {
        field_name: 1,
    }

    options = replace(
        connection_options,
        **overrides,
    )

    assert getattr(options, field_name) == 1


@pytest.mark.parametrize(
    "max_overflow",
    [0, 1, 5, 10, 100],
)
def test_valid_max_overflow(
    max_overflow: int,
) -> None:
    options = ConnectionOptions(
        max_overflow=max_overflow,
    )

    assert options.max_overflow == max_overflow


@pytest.mark.parametrize(
    "max_overflow",
    [-1, -10, True, False, "10", 1.5, None],
)
def test_invalid_max_overflow(
    max_overflow: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="max_overflow must be a non-negative integer",
    ):
        ConnectionOptions(
            max_overflow=max_overflow,
        )


# ---------------------------------------------------------
# Database health result
# ---------------------------------------------------------


def test_database_health_construction() -> None:
    health = DatabaseHealth(
        database="test_database",
        username="test_user",
        schema="public",
        server_version="17.12",
        latency_ms=25.5,
    )

    assert health.database == "test_database"
    assert health.username == "test_user"
    assert health.schema == "public"
    assert health.server_version == "17.12"
    assert health.latency_ms == 25.5


def test_database_health_is_immutable() -> None:
    health = DatabaseHealth(
        database="test_database",
        username="test_user",
        schema="public",
        server_version="17.12",
        latency_ms=25.5,
    )

    with pytest.raises(FrozenInstanceError):
        health.database = "another_database"  # noqa: B010


# ---------------------------------------------------------
# Engine creation
# ---------------------------------------------------------


def test_create_engine_with_explicit_configuration(
    database_config: DatabaseConfig,
    connection_options: ConnectionOptions,
) -> None:
    with patch(f"{MODULE}.create_engine") as factory:
        engine = create_database_engine(
            config=database_config,
            options=connection_options,
        )

    assert engine is factory.return_value

    factory.assert_called_once_with(
        database_config.url,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 10,
        },
        echo=False,
        hide_parameters=True,
    )


def test_create_engine_with_default_configuration(
    database_config: DatabaseConfig,
) -> None:
    with (
        patch(
            f"{MODULE}.load_database_config",
            return_value=database_config,
        ) as loader,
        patch(f"{MODULE}.create_engine") as factory,
    ):
        engine = create_database_engine()

    loader.assert_called_once_with()

    assert engine is factory.return_value

    factory.assert_called_once_with(
        database_config.url,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 10,
        },
        echo=False,
        hide_parameters=True,
    )


def test_explicit_configuration_bypasses_loader(
    database_config: DatabaseConfig,
) -> None:
    with (
        patch(f"{MODULE}.load_database_config") as loader,
        patch(f"{MODULE}.create_engine"),
    ):
        create_database_engine(
            config=database_config,
        )

    loader.assert_not_called()


def test_custom_engine_options(
    database_config: DatabaseConfig,
) -> None:
    options = ConnectionOptions(
        pool_size=2,
        max_overflow=0,
        pool_timeout=20,
        pool_recycle=900,
        connect_timeout=3,
    )

    with patch(f"{MODULE}.create_engine") as factory:
        create_database_engine(
            config=database_config,
            options=options,
        )

    factory.assert_called_once_with(
        database_config.url,
        pool_size=2,
        max_overflow=0,
        pool_timeout=20,
        pool_recycle=900,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 3,
        },
        echo=False,
        hide_parameters=True,
    )


def test_configuration_loading_failure() -> None:
    with (
        patch(
            f"{MODULE}.load_database_config",
            side_effect=ValueError("Missing database configuration"),
        ),
        patch(f"{MODULE}.create_engine") as factory,
    ):
        with pytest.raises(
            ValueError,
            match="Missing database configuration",
        ):
            create_database_engine()

    factory.assert_not_called()


def test_engine_creation_failure(
    database_config: DatabaseConfig,
) -> None:
    with patch(
        f"{MODULE}.create_engine",
        side_effect=RuntimeError("Engine creation failed"),
    ):
        with pytest.raises(
            RuntimeError,
            match="Engine creation failed",
        ):
            create_database_engine(
                config=database_config,
            )


def test_real_engine_creation_is_lazy(
    database_config: DatabaseConfig,
) -> None:
    engine = create_database_engine(
        config=database_config,
    )

    try:
        assert isinstance(engine, Engine)
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg"

        pool = engine.pool

        assert isinstance(pool, QueuePool)
        assert pool.size() == 5
        assert pool.checkedin() == 0
        assert pool.checkedout() == 0

    finally:
        engine.dispose()


def test_real_engine_custom_pool_size(
    database_config: DatabaseConfig,
) -> None:
    engine = create_database_engine(
        config=database_config,
        options=ConnectionOptions(
            pool_size=2,
            max_overflow=0,
        ),
    )

    try:
        pool = engine.pool

        assert isinstance(pool, QueuePool)
        assert pool.size() == 2
        assert pool.checkedout() == 0

    finally:
        engine.dispose()


def test_engine_password_is_masked(
    database_config: DatabaseConfig,
) -> None:
    engine = create_database_engine(
        config=database_config,
    )

    try:
        assert database_config.password not in str(engine.url)

        assert "***" in str(engine.url)

    finally:
        engine.dispose()


def test_engine_hides_sql_parameters(
    database_config: DatabaseConfig,
) -> None:
    engine = create_database_engine(
        config=database_config,
    )

    try:
        assert engine.hide_parameters is True
        assert engine.echo is False

    finally:
        engine.dispose()


# ---------------------------------------------------------
# Connection lifecycle management
# ---------------------------------------------------------


def test_database_connection_yields_connection(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
) -> None:
    context = mock_engine.connect.return_value
    context.__enter__.return_value = mock_connection

    with database_connection(mock_engine) as connection:
        assert connection is mock_connection

    mock_engine.connect.assert_called_once_with()

    context.__enter__.assert_called_once_with()

    context.__exit__.assert_called_once_with(
        None,
        None,
        None,
    )


def test_database_connection_propagates_exception(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
) -> None:
    context = mock_engine.connect.return_value
    context.__enter__.return_value = mock_connection
    context.__exit__.return_value = False

    error = RuntimeError("Query execution failed")

    with pytest.raises(RuntimeError) as caught:
        with database_connection(mock_engine):
            raise error

    assert caught.value is error

    context.__exit__.assert_called_once()

    arguments = context.__exit__.call_args.args

    assert arguments[0] is RuntimeError
    assert arguments[1] is error
    assert arguments[2] is not None


def test_database_connection_failure(
    mock_engine: MagicMock,
) -> None:
    error = OperationalError(
        None,
        None,
        RuntimeError("Database unavailable"),
    )

    mock_engine.connect.side_effect = error

    with pytest.raises(OperationalError) as caught:
        with database_connection(mock_engine):
            pytest.fail("Connection should not have been yielded")

    assert caught.value is error


def test_database_connection_does_not_dispose_engine(
    mock_engine: MagicMock,
) -> None:
    with database_connection(mock_engine):
        pass

    mock_engine.dispose.assert_not_called()


# ---------------------------------------------------------
# Transaction management
# ---------------------------------------------------------


def test_database_transaction_yields_connection(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
) -> None:
    context = mock_engine.begin.return_value
    context.__enter__.return_value = mock_connection

    with database_transaction(mock_engine) as connection:
        assert connection is mock_connection

    mock_engine.begin.assert_called_once_with()

    context.__enter__.assert_called_once_with()

    context.__exit__.assert_called_once_with(
        None,
        None,
        None,
    )


def test_database_transaction_propagates_exception(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
) -> None:
    context = mock_engine.begin.return_value
    context.__enter__.return_value = mock_connection
    context.__exit__.return_value = False

    error = RuntimeError("Transaction failed")

    with pytest.raises(RuntimeError) as caught:
        with database_transaction(mock_engine):
            raise error

    assert caught.value is error

    context.__exit__.assert_called_once()

    arguments = context.__exit__.call_args.args

    assert arguments[0] is RuntimeError
    assert arguments[1] is error
    assert arguments[2] is not None


def test_database_transaction_begin_failure(
    mock_engine: MagicMock,
) -> None:
    error = OperationalError(
        None,
        None,
        RuntimeError("Unable to begin transaction"),
    )

    mock_engine.begin.side_effect = error

    with pytest.raises(OperationalError) as caught:
        with database_transaction(mock_engine):
            pytest.fail("Transaction should not have started")

    assert caught.value is error


def test_database_transaction_does_not_dispose_engine(
    mock_engine: MagicMock,
) -> None:
    with database_transaction(mock_engine):
        pass

    mock_engine.dispose.assert_not_called()


# ---------------------------------------------------------
# Database health checks
# ---------------------------------------------------------


def test_database_health_check(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    context = mock_engine.connect.return_value
    context.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    health = check_database_health(mock_engine)

    assert isinstance(health, DatabaseHealth)
    assert health.database == "test_database"
    assert health.username == "test_user"
    assert health.schema == "public"
    assert health.server_version == "17.12"
    assert health.latency_ms >= 0

    mock_connection.execute.assert_called_once()


def test_health_check_executes_expected_sql(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    mock_engine.connect.return_value.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    check_database_health(mock_engine)

    statement = mock_connection.execute.call_args.args[0]

    sql = str(statement).lower()

    assert "current_database()" in sql
    assert "current_user" in sql
    assert "current_schema()" in sql
    assert "current_setting(" in sql
    assert "'server_version'" in sql


def test_health_check_latency_calculation(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    mock_engine.connect.return_value.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    with patch(
        f"{MODULE}.perf_counter",
        side_effect=[100.0, 100.025],
    ):
        health = check_database_health(mock_engine)

    assert health.latency_ms == 25.0


def test_health_check_latency_rounding(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    mock_engine.connect.return_value.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    with patch(
        f"{MODULE}.perf_counter",
        side_effect=[0.0, 0.01234567],
    ):
        health = check_database_health(mock_engine)

    assert health.latency_ms == 12.346


def test_health_check_closes_connection(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    context = mock_engine.connect.return_value
    context.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    check_database_health(mock_engine)

    context.__exit__.assert_called_once_with(
        None,
        None,
        None,
    )


def test_health_check_connection_failure(
    mock_engine: MagicMock,
) -> None:
    error = OperationalError(
        None,
        None,
        RuntimeError("PostgreSQL unavailable"),
    )

    mock_engine.connect.side_effect = error

    with pytest.raises(OperationalError) as caught:
        check_database_health(mock_engine)

    assert caught.value is error


def test_health_check_query_failure(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
) -> None:
    context = mock_engine.connect.return_value
    context.__enter__.return_value = mock_connection
    context.__exit__.return_value = False

    error = RuntimeError("Health query failed")

    mock_connection.execute.side_effect = error

    with pytest.raises(RuntimeError) as caught:
        check_database_health(mock_engine)

    assert caught.value is error

    context.__exit__.assert_called_once()


def test_health_check_missing_result_field(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    del health_result["server_version"]

    mock_engine.connect.return_value.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    with pytest.raises(
        KeyError,
        match="server_version",
    ):
        check_database_health(mock_engine)


def test_health_check_does_not_dispose_engine(
    mock_engine: MagicMock,
    mock_connection: MagicMock,
    health_result: dict[str, str],
) -> None:
    mock_engine.connect.return_value.__enter__.return_value = mock_connection

    mock_connection.execute.return_value.mappings.return_value.one.return_value = (
        health_result
    )

    check_database_health(mock_engine)

    mock_engine.dispose.assert_not_called()
