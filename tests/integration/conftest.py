from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from za_fuel_pipeline.database.config import DatabaseConfig
from za_fuel_pipeline.database.connection import (
    ConnectionOptions,
    check_database_health,
    create_database_engine,
    database_connection,
)
from za_fuel_pipeline.database.test_config import (
    TEST_DATABASE_NAME,
    load_test_database_config,
    validate_test_database_config,
)


def verify_test_database_identity(engine: Engine) -> None:
    """Verify that an engine connects to the dedicated test database."""

    with database_connection(engine) as connection:
        database_name = connection.execute(
            text("SELECT current_database()")
        ).scalar_one()

    if database_name != TEST_DATABASE_NAME:
        pytest.fail(
            "Unsafe database connection detected. "
            f"Expected {TEST_DATABASE_NAME}, "
            f"received {database_name}."
        )


@pytest.fixture(scope="session")
def postgres_config() -> DatabaseConfig:
    """Load the dedicated integration testing configuration."""

    config = load_test_database_config()

    validate_test_database_config(config)

    return config


@pytest.fixture
def postgres_engine(
    postgres_config: DatabaseConfig,
) -> Iterator[Engine]:
    """Provide an isolated engine for each integration test."""

    validate_test_database_config(postgres_config)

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
    """Verify test database availability and identity."""

    validate_test_database_config(postgres_config)

    engine = create_database_engine(
        config=postgres_config,
        options=ConnectionOptions(
            pool_size=1,
            max_overflow=0,
            connect_timeout=5,
        ),
    )

    try:
        verify_test_database_identity(engine)

        health = check_database_health(engine)

        assert health.database == TEST_DATABASE_NAME
        assert health.username == postgres_config.username

    finally:
        engine.dispose()
