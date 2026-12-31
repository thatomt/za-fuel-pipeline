from collections.abc import Mapping
from pathlib import Path

from za_fuel_pipeline.database.config import (
    DEFAULT_ENV_FILE,
    DatabaseConfig,
    load_database_config,
)
from za_fuel_pipeline.database.test_config import (
    ALLOWED_TEST_HOSTS,
    DEVELOPMENT_DATABASE_NAME,
    TEST_DATABASE_NAME,
    load_test_database_config,
    validate_test_database_config,
)

DEVELOPMENT_TARGET = "development"
TEST_TARGET = "test"

ALLOWED_MIGRATION_TARGETS = frozenset(
    {
        DEVELOPMENT_TARGET,
        TEST_TARGET,
    }
)


def validate_migration_target(target: str) -> None:
    """Reject unsupported database migration targets."""

    if target not in ALLOWED_MIGRATION_TARGETS:
        raise ValueError(
            f"Invalid migration target: {target!r}. Expected 'development' or 'test'."
        )


def resolve_migration_target(
    arguments: Mapping[str, str],
) -> str:
    """Resolve an explicitly selected Alembic database target."""

    target = arguments.get("target")

    if target is None or not target.strip():
        raise ValueError(
            "An explicit migration target is required. "
            "Use '-x target=test' or "
            "'-x target=development'."
        )

    validate_migration_target(target)

    return target


def validate_migration_database_config(
    config: DatabaseConfig,
    target: str,
) -> None:
    """Validate database configuration against the migration target."""

    validate_migration_target(target)

    if target == TEST_TARGET:
        validate_test_database_config(config)
        return

    if config.host not in ALLOWED_TEST_HOSTS:
        raise ValueError("Development migrations require a local PostgreSQL server.")

    if config.database != DEVELOPMENT_DATABASE_NAME:
        raise ValueError(
            f"Development migrations must target {DEVELOPMENT_DATABASE_NAME}."
        )


def load_migration_database_config(
    target: str,
    env_file: Path = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> DatabaseConfig:
    """Load a validated configuration for the selected migration target."""

    validate_migration_target(target)

    if target == TEST_TARGET:
        config = load_test_database_config(
            env_file=env_file,
            environ=environ,
        )
    else:
        config = load_database_config(
            env_file=env_file,
            environ=environ,
        )

    validate_migration_database_config(config, target)

    return config


def verify_migration_database_identity(
    actual_database: str,
    target: str,
) -> None:
    """Reject connections to an unexpected PostgreSQL database."""

    validate_migration_target(target)

    expected_database = (
        TEST_DATABASE_NAME if target == TEST_TARGET else DEVELOPMENT_DATABASE_NAME
    )

    if actual_database != expected_database:
        raise RuntimeError(
            "Unsafe migration database connection. "
            f"Expected {expected_database!r}, "
            f"received {actual_database!r}."
        )
