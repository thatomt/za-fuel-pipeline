from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from za_fuel_pipeline.database.config import (
    DEFAULT_ENV_FILE,
    DatabaseConfig,
    load_database_config,
)

DEVELOPMENT_DATABASE_NAME = "za_fuel_pipeline"
TEST_DATABASE_NAME = "za_fuel_pipeline_test"

ALLOWED_TEST_HOSTS = frozenset(
    {
        "127.0.0.1",
        "localhost",
        "::1",
    }
)


def validate_test_database_config(
    config: DatabaseConfig,
) -> None:
    """Reject unsafe integration testing database configurations."""

    if config.host not in ALLOWED_TEST_HOSTS:
        raise ValueError("Integration tests require a local PostgreSQL server.")

    if config.database != TEST_DATABASE_NAME:
        raise ValueError(f"Integration tests must target {TEST_DATABASE_NAME}.")


def load_test_database_config(
    env_file: Path = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> DatabaseConfig:
    """Construct a safe configuration for the dedicated test database."""

    development_config = load_database_config(
        env_file=env_file,
        environ=environ,
    )

    if development_config.database != DEVELOPMENT_DATABASE_NAME:
        raise ValueError("Unexpected development database configuration.")

    test_config = replace(
        development_config,
        database=TEST_DATABASE_NAME,
    )

    validate_test_database_config(test_config)

    return test_config
