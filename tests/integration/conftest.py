from collections.abc import Iterator

import pytest
from sqlalchemy.engine import Engine

from za_fuel_pipeline.database.config import (
    DatabaseConfig,
    load_database_config,
)
from za_fuel_pipeline.database.connection import (
    ConnectionOptions,
    check_database_health,
    create_database_engine,
)


@pytest.fixture(scope="session")
def postgres_config() -> DatabaseConfig:
    """Load and validate the local PostgreSQL configuration."""

    config = load_database_config()

    if config.host not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        pytest.fail("Integration tests require a local PostgreSQL server.")

    if config.database != "za_fuel_pipeline":
        pytest.fail("Unexpected database configured for integration tests.")

    return config


@pytest.fixture
def postgres_engine(
    postgres_config: DatabaseConfig,
) -> Iterator[Engine]:
    """Provide an isolated engine for each integration test."""

    engine = create_database_engine(
        config=postgres_config,
        options=ConnectionOptions(
            pool_size=1,
            max_overflow=0,
            pool_timeout=3,
            pool_recycle=1800,
            connect_timeout=5,
        ),
    )

    try:
        yield engine

    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def postgres_available(
    postgres_config: DatabaseConfig,
) -> None:
    """Verify PostgreSQL availability before integration testing."""

    engine = create_database_engine(
        config=postgres_config,
        options=ConnectionOptions(
            pool_size=1,
            max_overflow=0,
            connect_timeout=5,
        ),
    )

    try:
        health = check_database_health(engine)

        assert health.database == postgres_config.database
        assert health.username == postgres_config.username

    finally:
        engine.dispose()
