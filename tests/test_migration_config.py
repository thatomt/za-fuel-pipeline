from dataclasses import replace
from pathlib import Path

import pytest

from za_fuel_pipeline.database.config import DatabaseConfig
from za_fuel_pipeline.database.migration_config import (
    ALLOWED_MIGRATION_TARGETS,
    DEVELOPMENT_TARGET,
    TEST_TARGET,
    load_migration_database_config,
    resolve_migration_target,
    validate_migration_database_config,
    validate_migration_target,
    verify_migration_database_identity,
)
from za_fuel_pipeline.database.test_config import (
    DEVELOPMENT_DATABASE_NAME,
    TEST_DATABASE_NAME,
)


@pytest.fixture
def database_environment() -> dict[str, str]:
    """Provide synthetic database environment settings."""

    return {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5433",
        "POSTGRES_DB": DEVELOPMENT_DATABASE_NAME,
        "POSTGRES_USER": "migration_admin",
        "POSTGRES_PASSWORD": "synthetic_password",
    }


@pytest.fixture
def development_config() -> DatabaseConfig:
    """Provide a valid development database configuration."""

    return DatabaseConfig(
        host="127.0.0.1",
        port=5433,
        database=DEVELOPMENT_DATABASE_NAME,
        username="migration_admin",
        password="synthetic_password",
    )


@pytest.fixture
def test_config(
    development_config: DatabaseConfig,
) -> DatabaseConfig:
    """Provide a valid integration testing configuration."""

    return replace(
        development_config,
        database=TEST_DATABASE_NAME,
    )


# Migration target constants


def test_development_target_constant() -> None:
    assert DEVELOPMENT_TARGET == "development"


def test_test_target_constant() -> None:
    assert TEST_TARGET == "test"


def test_allowed_migration_targets() -> None:
    assert ALLOWED_MIGRATION_TARGETS == frozenset({"development", "test"})


# Migration target validation


@pytest.mark.parametrize(
    "target",
    ["development", "test"],
)
def test_valid_migration_targets(target: str) -> None:
    validate_migration_target(target)


@pytest.mark.parametrize(
    "target",
    [
        "",
        "production",
        "staging",
        "local",
        "dev",
        "testing",
        "TEST",
        "Development",
        " test",
        "development ",
    ],
)
def test_invalid_migration_targets(target: str) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid migration target",
    ):
        validate_migration_target(target)


# Explicit target resolution


@pytest.mark.parametrize(
    "target",
    ["development", "test"],
)
def test_resolve_valid_migration_target(target: str) -> None:
    assert resolve_migration_target({"target": target}) == target


def test_resolve_missing_target() -> None:
    with pytest.raises(
        ValueError,
        match="An explicit migration target is required",
    ):
        resolve_migration_target({})


@pytest.mark.parametrize(
    "target",
    ["", " ", "\t", "\n"],
)
def test_resolve_blank_target(target: str) -> None:
    with pytest.raises(
        ValueError,
        match="An explicit migration target is required",
    ):
        resolve_migration_target({"target": target})


def test_resolve_unsupported_target() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid migration target",
    ):
        resolve_migration_target({"target": "production"})


def test_resolve_target_with_additional_arguments() -> None:
    arguments = {
        "target": "test",
        "additional_option": "value",
    }

    assert resolve_migration_target(arguments) == "test"


def test_unrelated_arguments_do_not_supply_target() -> None:
    with pytest.raises(
        ValueError,
        match="An explicit migration target is required",
    ):
        resolve_migration_target({"database": "test"})


def test_target_resolution_does_not_modify_arguments() -> None:
    arguments = {"target": "development"}
    original = arguments.copy()

    resolve_migration_target(arguments)

    assert arguments == original


# Database configuration validation


def test_valid_development_configuration(
    development_config: DatabaseConfig,
) -> None:
    validate_migration_database_config(
        development_config,
        DEVELOPMENT_TARGET,
    )


def test_valid_test_configuration(
    test_config: DatabaseConfig,
) -> None:
    validate_migration_database_config(
        test_config,
        TEST_TARGET,
    )


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "localhost", "::1"],
)
def test_development_accepts_local_hosts(
    development_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(development_config, host=host)

    validate_migration_database_config(
        config,
        DEVELOPMENT_TARGET,
    )


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "localhost", "::1"],
)
def test_testing_accepts_local_hosts(
    test_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(test_config, host=host)

    validate_migration_database_config(
        config,
        TEST_TARGET,
    )


@pytest.mark.parametrize(
    "host",
    [
        "192.168.1.10",
        "10.0.0.1",
        "production.example.com",
        "0.0.0.0",
        "postgres",
        "localhost.example.com",
    ],
)
def test_development_rejects_remote_hosts(
    development_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(development_config, host=host)

    with pytest.raises(
        ValueError,
        match="Development migrations require a local PostgreSQL server",
    ):
        validate_migration_database_config(
            config,
            DEVELOPMENT_TARGET,
        )


@pytest.mark.parametrize(
    "host",
    [
        "192.168.1.10",
        "production.example.com",
        "0.0.0.0",
    ],
)
def test_testing_rejects_remote_hosts(
    test_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(test_config, host=host)

    with pytest.raises(
        ValueError,
        match="Integration tests require a local PostgreSQL server",
    ):
        validate_migration_database_config(
            config,
            TEST_TARGET,
        )


@pytest.mark.parametrize(
    "database",
    [
        TEST_DATABASE_NAME,
        "postgres",
        "template0",
        "template1",
        "production",
        "analytics",
    ],
)
def test_development_rejects_incorrect_databases(
    development_config: DatabaseConfig,
    database: str,
) -> None:
    config = replace(
        development_config,
        database=database,
    )

    with pytest.raises(
        ValueError,
        match="Development migrations must target",
    ):
        validate_migration_database_config(
            config,
            DEVELOPMENT_TARGET,
        )


@pytest.mark.parametrize(
    "database",
    [
        DEVELOPMENT_DATABASE_NAME,
        "postgres",
        "production",
        "analytics",
    ],
)
def test_testing_rejects_incorrect_databases(
    test_config: DatabaseConfig,
    database: str,
) -> None:
    config = replace(test_config, database=database)

    with pytest.raises(
        ValueError,
        match="Integration tests must target",
    ):
        validate_migration_database_config(
            config,
            TEST_TARGET,
        )


def test_configuration_validation_rejects_invalid_target(
    development_config: DatabaseConfig,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid migration target",
    ):
        validate_migration_database_config(
            development_config,
            "production",
        )


# Migration configuration loading


@pytest.mark.parametrize(
    ("target", "expected_database"),
    [
        (DEVELOPMENT_TARGET, DEVELOPMENT_DATABASE_NAME),
        (TEST_TARGET, TEST_DATABASE_NAME),
    ],
)
def test_load_migration_configuration(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
    expected_database: str,
) -> None:
    config = load_migration_database_config(
        target,
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert isinstance(config, DatabaseConfig)
    assert config.database == expected_database


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_loading_preserves_connection_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    config = load_migration_database_config(
        target,
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert config.host == "127.0.0.1"
    assert config.port == 5433
    assert config.username == "migration_admin"
    assert config.password == "synthetic_password"


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_loading_masks_password(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    config = load_migration_database_config(
        target,
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert "synthetic_password" not in repr(config)
    assert "synthetic_password" not in config.safe_url
    assert "***" in config.safe_url


def test_loading_rejects_invalid_target(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid migration target",
    ):
        load_migration_database_config(
            "production",
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_loading_rejects_remote_database(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    database_environment["POSTGRES_HOST"] = "production.example.com"

    with pytest.raises(
        ValueError,
        match="require a local PostgreSQL server",
    ):
        load_migration_database_config(
            target,
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_loading_rejects_unexpected_database(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    database_environment["POSTGRES_DB"] = "production"

    with pytest.raises(ValueError):
        load_migration_database_config(
            target,
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
@pytest.mark.parametrize(
    "setting",
    [
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ],
)
def test_loading_rejects_missing_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
    setting: str,
) -> None:
    del database_environment[setting]

    with pytest.raises(ValueError):
        load_migration_database_config(
            target,
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_loading_preserves_environment_mapping(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    original = database_environment.copy()

    load_migration_database_config(
        target,
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert database_environment == original


# Environment file handling


@pytest.mark.parametrize(
    ("target", "expected_database"),
    [
        (DEVELOPMENT_TARGET, DEVELOPMENT_DATABASE_NAME),
        (TEST_TARGET, TEST_DATABASE_NAME),
    ],
)
def test_load_from_environment_file(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
    expected_database: str,
) -> None:
    env_file = tmp_path / ".env"

    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in database_environment.items()),
        encoding="utf-8",
    )

    config = load_migration_database_config(
        target,
        env_file=env_file,
        environ={},
    )

    assert config.database == expected_database
    assert config.username == "migration_admin"
    assert config.port == 5433


@pytest.mark.parametrize(
    "target",
    [DEVELOPMENT_TARGET, TEST_TARGET],
)
def test_environment_overrides_file_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
    target: str,
) -> None:
    env_file = tmp_path / ".env"

    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in database_environment.items()),
        encoding="utf-8",
    )

    config = load_migration_database_config(
        target,
        env_file=env_file,
        environ={
            "POSTGRES_PORT": "5434",
            "POSTGRES_USER": "override_admin",
        },
    )

    assert config.port == 5434
    assert config.username == "override_admin"


# Database identity verification


@pytest.mark.parametrize(
    ("actual_database", "target"),
    [
        (DEVELOPMENT_DATABASE_NAME, DEVELOPMENT_TARGET),
        (TEST_DATABASE_NAME, TEST_TARGET),
    ],
)
def test_correct_database_identity(
    actual_database: str,
    target: str,
) -> None:
    verify_migration_database_identity(
        actual_database,
        target,
    )


@pytest.mark.parametrize(
    ("actual_database", "target"),
    [
        (DEVELOPMENT_DATABASE_NAME, TEST_TARGET),
        (TEST_DATABASE_NAME, DEVELOPMENT_TARGET),
        ("postgres", DEVELOPMENT_TARGET),
        ("postgres", TEST_TARGET),
        ("production", DEVELOPMENT_TARGET),
        ("production", TEST_TARGET),
        ("", DEVELOPMENT_TARGET),
        ("", TEST_TARGET),
    ],
)
def test_incorrect_database_identity(
    actual_database: str,
    target: str,
) -> None:
    with pytest.raises(
        RuntimeError,
        match="Unsafe migration database connection",
    ):
        verify_migration_database_identity(
            actual_database,
            target,
        )


def test_identity_verification_rejects_invalid_target() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid migration target",
    ):
        verify_migration_database_identity(
            DEVELOPMENT_DATABASE_NAME,
            "production",
        )


def test_identity_error_contains_expected_and_actual_database() -> None:
    with pytest.raises(RuntimeError) as exc_info:
        verify_migration_database_identity(
            DEVELOPMENT_DATABASE_NAME,
            TEST_TARGET,
        )

    message = str(exc_info.value)

    assert f"Expected {TEST_DATABASE_NAME!r}" in message
    assert f"received {DEVELOPMENT_DATABASE_NAME!r}" in message
