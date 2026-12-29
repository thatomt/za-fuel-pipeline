"""Integration tests for live PostgreSQL connections."""

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool

from za_fuel_pipeline.database.config import DatabaseConfig
from za_fuel_pipeline.database.connection import (
    DatabaseHealth,
    check_database_health,
    database_connection,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("postgres_available"),
]


def test_postgres_connectivity(
    postgres_engine: Engine,
) -> None:
    """Verify that PostgreSQL accepts a connection."""

    with database_connection(postgres_engine) as connection:
        assert not connection.closed

        result = connection.execute(text("SELECT 1")).scalar_one()

        assert result == 1


def test_postgres_database_name(
    postgres_engine: Engine,
    postgres_config: DatabaseConfig,
) -> None:
    """Verify that the expected database is connected."""

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT current_database()")).scalar_one()

        assert result == postgres_config.database


def test_postgres_authenticated_user(
    postgres_engine: Engine,
    postgres_config: DatabaseConfig,
) -> None:
    """Verify the authenticated PostgreSQL user."""

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT current_user")).scalar_one()

        assert result == postgres_config.username


def test_postgres_server_version(
    postgres_engine: Engine,
) -> None:
    """Verify that PostgreSQL 17 is running."""

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SHOW server_version")).scalar_one()

        assert str(result).startswith("17.")


def test_postgres_default_schema(
    postgres_engine: Engine,
) -> None:
    """Verify the current database schema."""

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT current_schema()")).scalar_one()

        assert result == "public"


def test_postgres_health_check(
    postgres_engine: Engine,
    postgres_config: DatabaseConfig,
) -> None:
    """Verify health information from the real server."""

    health = check_database_health(postgres_engine)

    assert isinstance(health, DatabaseHealth)
    assert health.database == postgres_config.database
    assert health.username == postgres_config.username
    assert health.schema == "public"
    assert health.server_version.startswith("17.")
    assert health.latency_ms >= 0


def test_postgres_connection_cleanup(
    postgres_engine: Engine,
) -> None:
    """Verify that connections are closed after use."""

    with database_connection(postgres_engine) as connection:
        assert not connection.closed

        connection.execute(text("SELECT 1"))

    assert connection.closed


def test_postgres_pool_initial_state(
    postgres_engine: Engine,
) -> None:
    """Verify that connections are created lazily."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)
    assert pool.size() == 1
    assert pool.checkedin() == 0
    assert pool.checkedout() == 0


def test_postgres_pool_checkout(
    postgres_engine: Engine,
) -> None:
    """Verify pool checkout and check-in behaviour."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    with database_connection(postgres_engine) as connection:
        connection.execute(text("SELECT 1"))

        assert pool.checkedout() == 1
        assert pool.checkedin() == 0

    assert pool.checkedout() == 0
    assert pool.checkedin() == 1


def test_postgres_session_reuse(
    postgres_engine: Engine,
) -> None:
    """Verify that the pool reuses a PostgreSQL session."""

    with database_connection(postgres_engine) as connection:
        first_pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

    with database_connection(postgres_engine) as connection:
        second_pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()

    assert first_pid == second_pid


def test_postgres_repeated_connections(
    postgres_engine: Engine,
) -> None:
    """Verify repeated connection use without resource leaks."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    for _ in range(10):
        with database_connection(postgres_engine) as connection:
            result = connection.execute(text("SELECT 1")).scalar_one()

            assert result == 1

        assert pool.checkedout() == 0

    assert pool.checkedin() == 1


def test_postgres_connection_cleanup_after_exception(
    postgres_engine: Engine,
) -> None:
    """Verify connection cleanup when application code fails."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    with pytest.raises(
        RuntimeError,
        match="Intentional failure",
    ):
        with database_connection(postgres_engine) as connection:
            connection.execute(text("SELECT 1"))

            raise RuntimeError("Intentional failure")

    assert pool.checkedout() == 0

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

        assert result == 1


def test_postgres_parameterised_query(
    postgres_engine: Engine,
) -> None:
    """Verify parameter binding against PostgreSQL."""

    value = "South Africa's fuel prices"

    with database_connection(postgres_engine) as connection:
        result = connection.execute(
            text("SELECT CAST(:value AS TEXT)"),
            {"value": value},
        ).scalar_one()

        assert result == value


def test_postgres_multiple_health_checks(
    postgres_engine: Engine,
) -> None:
    """Verify repeated health checks without connection leaks."""

    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    for _ in range(5):
        health = check_database_health(postgres_engine)

        assert health.latency_ms >= 0
        assert pool.checkedout() == 0

    assert pool.checkedin() == 1
