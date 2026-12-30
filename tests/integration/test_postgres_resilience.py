from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import (
    DBAPIError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import QueuePool

from za_fuel_pipeline.database.config import DatabaseConfig
from za_fuel_pipeline.database.connection import (
    ConnectionOptions,
    check_database_health,
    create_database_engine,
    database_connection,
    database_transaction,
)
from za_fuel_pipeline.database.test_config import TEST_DATABASE_NAME

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("postgres_available"),
]


def get_backend_pid(engine: Engine) -> int:
    """Retrieve the active PostgreSQL backend process ID."""

    with database_connection(engine) as connection:
        result = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

        return int(result)


# Connection pool exhaustion


def test_pool_exhaustion(
    postgres_engine: Engine,
) -> None:
    """Reject additional connections when the pool is exhausted."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    with database_connection(postgres_engine) as connection:
        connection.execute(text("SELECT 1"))

        assert pool.checkedout() == 1

        with pytest.raises(PoolTimeoutError):
            with database_connection(postgres_engine):
                pytest.fail("An exhausted pool granted another connection.")

    assert pool.checkedout() == 0


def test_pool_recovery_after_exhaustion(
    postgres_engine: Engine,
) -> None:
    """Allow connections again after pool resources are released."""

    with database_connection(postgres_engine) as connection:
        connection.execute(text("SELECT 1"))

        with pytest.raises(PoolTimeoutError):
            with database_connection(postgres_engine):
                pytest.fail("Unexpected connection acquired.")

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

    assert result == 1


def test_pool_state_after_timeout(
    postgres_engine: Engine,
) -> None:
    """Preserve pool accounting after a connection timeout."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    with database_connection(postgres_engine):
        with pytest.raises(PoolTimeoutError):
            with database_connection(postgres_engine):
                pytest.fail("Unexpected connection acquired.")

        assert pool.checkedout() == 1
        assert pool.checkedin() == 0

    assert pool.checkedout() == 0
    assert pool.checkedin() == 1


# Connection invalidation


def test_invalidated_connection_is_replaced(
    postgres_engine: Engine,
) -> None:
    """Replace an explicitly invalidated database connection."""

    with database_connection(postgres_engine) as connection:
        first_pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

        connection.invalidate()

        assert connection.invalidated

    second_pid = get_backend_pid(postgres_engine)

    assert first_pid != second_pid


def test_connection_usable_after_invalidation(
    postgres_engine: Engine,
) -> None:
    """Verify successful queries after connection replacement."""

    with database_connection(postgres_engine) as connection:
        connection.invalidate()

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 42")).scalar_one()

    assert result == 42


def test_repeated_connection_invalidation(
    postgres_engine: Engine,
) -> None:
    """Recover from multiple invalidated connections."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    backend_pids: set[int] = set()

    for _ in range(3):
        with database_connection(postgres_engine) as connection:
            pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

            backend_pids.add(int(pid))

            connection.invalidate()

        assert pool.checkedout() == 0

    assert len(backend_pids) == 3

    health = check_database_health(postgres_engine)

    assert health.database == TEST_DATABASE_NAME


# Stale connection recovery


def test_pool_pre_ping_recovers_disconnected_session(
    postgres_engine: Engine,
) -> None:
    """Replace a disconnected idle connection during checkout."""

    with database_connection(postgres_engine) as connection:
        first_pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

        driver_connection = connection.connection.driver_connection

        assert driver_connection is not None

    # Simulate a disconnected idle database session.
    driver_connection.close()

    second_pid = get_backend_pid(postgres_engine)

    assert first_pid != second_pid

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

    assert result == 1


# Engine disposal


def test_engine_disposal_releases_idle_connections(
    postgres_engine: Engine,
) -> None:
    """Release idle pooled connections when disposing an engine."""

    get_backend_pid(postgres_engine)

    old_pool = postgres_engine.pool

    assert isinstance(old_pool, QueuePool)
    assert old_pool.checkedin() == 1

    postgres_engine.dispose()

    assert old_pool.checkedin() == 0

    new_pool = postgres_engine.pool

    assert isinstance(new_pool, QueuePool)
    assert new_pool is not old_pool
    assert new_pool.checkedin() == 0


def test_engine_usable_after_disposal(
    postgres_engine: Engine,
) -> None:
    """Verify that a disposed engine can establish new connections."""

    first_pid = get_backend_pid(postgres_engine)

    postgres_engine.dispose()

    second_pid = get_backend_pid(postgres_engine)

    assert first_pid != second_pid


def test_repeated_engine_disposal(
    postgres_engine: Engine,
) -> None:
    """Verify that repeated disposal remains safe."""

    for _ in range(3):
        postgres_engine.dispose()

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

    assert result == 1


# Authentication and database failures


def test_invalid_password_rejected(
    postgres_config: DatabaseConfig,
) -> None:
    """Reject a connection using incorrect credentials."""

    invalid_config = replace(
        postgres_config,
        password=postgres_config.password + "_invalid",
    )

    engine = create_database_engine(
        config=invalid_config,
        options=ConnectionOptions(
            pool_size=1,
            max_overflow=0,
            connect_timeout=5,
        ),
    )

    try:
        with pytest.raises(OperationalError):
            with database_connection(engine):
                pytest.fail("PostgreSQL accepted an invalid password.")

    finally:
        engine.dispose()


def test_invalid_database_rejected(
    postgres_config: DatabaseConfig,
) -> None:
    """Reject connections to a nonexistent database."""

    invalid_config = replace(
        postgres_config,
        database="za_fuel_nonexistent_test_database",
    )

    engine = create_database_engine(
        config=invalid_config,
        options=ConnectionOptions(
            pool_size=1,
            max_overflow=0,
            connect_timeout=5,
        ),
    )

    try:
        with pytest.raises(OperationalError):
            with database_connection(engine):
                pytest.fail("Unexpected database connection established.")

    finally:
        engine.dispose()


# SQL failure recovery


def test_invalid_sql_statement_rejected(
    postgres_engine: Engine,
) -> None:
    """Reject invalid SQL statements."""

    with pytest.raises(ProgrammingError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(text("SELECT FROM WHERE"))


def test_connection_recovers_after_invalid_sql(
    postgres_engine: Engine,
) -> None:
    """Allow valid queries after a failed SQL statement."""

    with pytest.raises(ProgrammingError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(text("SELECT FROM WHERE"))

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 100")).scalar_one()

    assert result == 100


def test_division_by_zero_recovery(
    postgres_engine: Engine,
) -> None:
    """Recover from a PostgreSQL arithmetic error."""

    with pytest.raises(DBAPIError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(text("SELECT 1 / 0"))

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 10 / 2")).scalar_one()

    assert result == 5


def test_repeated_sql_failures_do_not_leak_connections(
    postgres_engine: Engine,
) -> None:
    """Preserve connection pool resources after repeated failures."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    for _ in range(5):
        with pytest.raises(DBAPIError):
            with database_transaction(postgres_engine) as connection:
                connection.execute(text("SELECT 1 / 0"))

        assert pool.checkedout() == 0

    assert pool.checkedin() == 1

    health = check_database_health(postgres_engine)

    assert health.database == TEST_DATABASE_NAME
    assert pool.checkedout() == 0
