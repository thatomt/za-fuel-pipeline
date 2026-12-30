from dataclasses import replace
from pathlib import Path

import pytest

from za_fuel_pipeline.database.config import (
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


@pytest.fixture
def database_environment() -> dict[str, str]:
    """Provide synthetic development database settings."""

    return {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5433",
        "POSTGRES_DB": "za_fuel_pipeline",
        "POSTGRES_USER": "test_admin",
        "POSTGRES_PASSWORD": "synthetic_password",
    }


@pytest.fixture
def valid_test_config() -> DatabaseConfig:
    """Provide a valid test database configuration."""

    return DatabaseConfig(
        host="127.0.0.1",
        port=5433,
        database="za_fuel_pipeline_test",
        username="test_admin",
        password="synthetic_password",
    )


# Configuration constants


def test_development_database_name() -> None:
    assert DEVELOPMENT_DATABASE_NAME == "za_fuel_pipeline"


def test_test_database_name() -> None:
    assert TEST_DATABASE_NAME == "za_fuel_pipeline_test"


def test_database_names_are_different() -> None:
    assert DEVELOPMENT_DATABASE_NAME != TEST_DATABASE_NAME


def test_allowed_test_hosts() -> None:
    assert ALLOWED_TEST_HOSTS == frozenset({"127.0.0.1", "localhost", "::1"})


# Safety validation


def test_valid_test_configuration(
    valid_test_config: DatabaseConfig,
) -> None:
    validate_test_database_config(valid_test_config)


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "localhost",
        "::1",
    ],
)
def test_local_hosts_are_accepted(
    valid_test_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(valid_test_config, host=host)

    validate_test_database_config(config)


@pytest.mark.parametrize(
    "host",
    [
        "192.168.1.100",
        "10.0.0.1",
        "8.8.8.8",
        "production.example.com",
        "postgres.example.com",
        "0.0.0.0",
        "postgres",
        "host.docker.internal",
        "localhost.example.com",
        "127.0.0.2",
    ],
)
def test_non_local_hosts_are_rejected(
    valid_test_config: DatabaseConfig,
    host: str,
) -> None:
    config = replace(valid_test_config, host=host)

    with pytest.raises(
        ValueError,
        match="Integration tests require a local PostgreSQL server",
    ):
        validate_test_database_config(config)


@pytest.mark.parametrize(
    "database",
    [
        "za_fuel_pipeline",
        "postgres",
        "template0",
        "template1",
        "production",
        "analytics",
        "za_fuel_pipeline_test_backup",
        "ZA_FUEL_PIPELINE_TEST",
    ],
)
def test_unsafe_database_names_are_rejected(
    valid_test_config: DatabaseConfig,
    database: str,
) -> None:
    config = replace(
        valid_test_config,
        database=database,
    )

    with pytest.raises(
        ValueError,
        match="Integration tests must target za_fuel_pipeline_test",
    ):
        validate_test_database_config(config)


# Configuration loading


def test_load_test_database_config(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert isinstance(config, DatabaseConfig)
    assert config.database == TEST_DATABASE_NAME


def test_preserve_connection_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert config.host == "127.0.0.1"
    assert config.port == 5433
    assert config.username == "test_admin"
    assert config.password == "synthetic_password"


def test_development_configuration_remains_unchanged(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    env_file = tmp_path / ".env"

    development_config = load_database_config(
        env_file=env_file,
        environ=database_environment,
    )

    test_config = load_test_database_config(
        env_file=env_file,
        environ=database_environment,
    )

    assert development_config.database == DEVELOPMENT_DATABASE_NAME
    assert test_config.database == TEST_DATABASE_NAME
    assert development_config is not test_config


def test_environment_mapping_is_not_modified(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    original_environment = database_environment.copy()

    load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert database_environment == original_environment


def test_password_is_hidden_in_representation(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert "synthetic_password" not in repr(config)


def test_password_is_hidden_in_safe_url(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert "synthetic_password" not in config.safe_url
    assert "***" in config.safe_url
    assert config.safe_url.endswith("/za_fuel_pipeline_test")


@pytest.mark.parametrize(
    "database",
    [
        "postgres",
        "production",
        "analytics",
        "za_fuel_pipeline_test",
        "another_database",
    ],
)
def test_unexpected_development_database_rejected(
    tmp_path: Path,
    database_environment: dict[str, str],
    database: str,
) -> None:
    database_environment["POSTGRES_DB"] = database

    with pytest.raises(
        ValueError,
        match="Unexpected development database configuration",
    ):
        load_test_database_config(
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "host",
    [
        "production.example.com",
        "192.168.1.100",
        "0.0.0.0",
    ],
)
def test_loading_rejects_remote_hosts(
    tmp_path: Path,
    database_environment: dict[str, str],
    host: str,
) -> None:
    database_environment["POSTGRES_HOST"] = host

    with pytest.raises(
        ValueError,
        match="Integration tests require a local PostgreSQL server",
    ):
        load_test_database_config(
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "setting",
    [
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ],
)
def test_missing_required_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
    setting: str,
) -> None:
    del database_environment[setting]

    with pytest.raises(
        ValueError,
        match=f"Missing required database setting: {setting}",
    ):
        load_test_database_config(
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


@pytest.mark.parametrize(
    "port",
    [
        "0",
        "-1",
        "65536",
        "invalid",
        "54.33",
    ],
)
def test_invalid_ports_are_rejected(
    tmp_path: Path,
    database_environment: dict[str, str],
    port: str,
) -> None:
    database_environment["POSTGRES_PORT"] = port

    with pytest.raises(ValueError):
        load_test_database_config(
            env_file=tmp_path / ".env",
            environ=database_environment,
        )


def test_custom_valid_port(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    database_environment["POSTGRES_PORT"] = "5434"

    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert config.port == 5434


# Environment file handling


def test_load_configuration_from_env_file(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    env_file = tmp_path / ".env"

    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in database_environment.items()),
        encoding="utf-8",
    )

    config = load_test_database_config(
        env_file=env_file,
        environ={},
    )

    assert config.database == TEST_DATABASE_NAME
    assert config.username == "test_admin"
    assert config.port == 5433


def test_environment_overrides_file_settings(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    env_file = tmp_path / ".env"

    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in database_environment.items()),
        encoding="utf-8",
    )

    config = load_test_database_config(
        env_file=env_file,
        environ={
            "POSTGRES_PORT": "5434",
            "POSTGRES_USER": "override_admin",
        },
    )

    assert config.database == TEST_DATABASE_NAME
    assert config.port == 5434
    assert config.username == "override_admin"


def test_default_host_and_port(
    tmp_path: Path,
    database_environment: dict[str, str],
) -> None:
    del database_environment["POSTGRES_HOST"]
    del database_environment["POSTGRES_PORT"]

    config = load_test_database_config(
        env_file=tmp_path / ".env",
        environ=database_environment,
    )

    assert config.host == "127.0.0.1"
    assert config.port == 5433
    assert config.database == TEST_DATABASE_NAME
