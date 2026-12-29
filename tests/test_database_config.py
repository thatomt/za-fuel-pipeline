import os
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import URL, make_url

from za_fuel_pipeline.database.config import (
    DATABASE_DRIVER,
    DEFAULT_ENV_FILE,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DatabaseConfig,
    load_database_config,
    parse_port,
    require_setting,
)


@pytest.fixture
def valid_config() -> DatabaseConfig:
    """Return valid synthetic database settings."""

    return DatabaseConfig(
        host="127.0.0.1",
        port=5433,
        database="test_database",
        username="test_user",
        password="synthetic_test_password",
    )


@pytest.fixture
def valid_environment() -> dict[str, str]:
    """Return synthetic environment variables."""

    return {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5433",
        "POSTGRES_DB": "test_database",
        "POSTGRES_USER": "test_user",
        "POSTGRES_PASSWORD": "synthetic_test_password",
    }


@pytest.fixture
def env_file(
    tmp_path: Path,
    valid_environment: dict[str, str],
) -> Path:
    """Create an isolated environment configuration file."""

    path = tmp_path / ".env"

    content = "\n".join(f"{key}={value}" for key, value in valid_environment.items())

    path.write_text(
        content + "\n",
        encoding="utf-8",
    )

    return path


# ---------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------


def test_default_environment_file() -> None:
    assert DEFAULT_ENV_FILE == Path(".env")


def test_default_host() -> None:
    assert DEFAULT_HOST == "127.0.0.1"


def test_default_port() -> None:
    assert DEFAULT_PORT == 5433


def test_database_driver() -> None:
    assert DATABASE_DRIVER == "postgresql+psycopg"


# ---------------------------------------------------------
# DatabaseConfig construction
# ---------------------------------------------------------


def test_valid_configuration(
    valid_config: DatabaseConfig,
) -> None:
    assert valid_config.host == "127.0.0.1"
    assert valid_config.port == 5433
    assert valid_config.database == "test_database"
    assert valid_config.username == "test_user"
    assert valid_config.password == "synthetic_test_password"


def test_configuration_is_immutable(
    valid_config: DatabaseConfig,
) -> None:
    with pytest.raises(FrozenInstanceError):
        setattr(valid_config, "port", 5432)  # noqa: B010


@pytest.mark.parametrize(
    "field_name",
    ["host", "database", "username"],
)
@pytest.mark.parametrize(
    "invalid_value",
    ["", " ", "\t", "\n", None, 123, True],
)
def test_invalid_text_fields(
    valid_config: DatabaseConfig,
    field_name: str,
    invalid_value: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match=f"Database {field_name} must not be empty",
    ):
        replace(
            valid_config,
            **{field_name: invalid_value},
        )


@pytest.mark.parametrize(
    "field_name",
    ["host", "database", "username"],
)
@pytest.mark.parametrize(
    "invalid_value",
    [" leading", "trailing ", "\tvalue"],
)
def test_surrounding_whitespace(
    valid_config: DatabaseConfig,
    field_name: str,
    invalid_value: str,
) -> None:
    overrides: dict[str, Any] = {
        field_name: invalid_value,
    }

    with pytest.raises(
        ValueError,
        match="contains surrounding whitespace",
    ):
        replace(valid_config, **overrides)


@pytest.mark.parametrize(
    "invalid_password",
    ["", " ", "\t", None, 123, False],
)
def test_invalid_password(
    valid_config: DatabaseConfig,
    invalid_password: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Database password must not be empty",
    ):
        replace(
            valid_config,
            password=invalid_password,
        )


def test_password_whitespace_is_preserved(
    valid_config: DatabaseConfig,
) -> None:
    config = replace(
        valid_config,
        password=" password with spaces ",
    )

    assert config.password == " password with spaces "


@pytest.mark.parametrize(
    "port",
    [1, 5432, 5433, 65535],
)
def test_valid_port_boundaries(
    valid_config: DatabaseConfig,
    port: int,
) -> None:
    config = replace(valid_config, port=port)

    assert config.port == port


@pytest.mark.parametrize(
    "port",
    [0, -1, 65536, 100000],
)
def test_invalid_port_range(
    valid_config: DatabaseConfig,
    port: int,
) -> None:
    with pytest.raises(
        ValueError,
        match="between 1 and 65535",
    ):
        replace(valid_config, port=port)


@pytest.mark.parametrize(
    "port",
    ["5433", 5433.0, True, False, None],
)
def test_invalid_port_type(
    valid_config: DatabaseConfig,
    port: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="port must be an integer",
    ):
        replace(valid_config, port=port)


# ---------------------------------------------------------
# SQLAlchemy URL and credential protection
# ---------------------------------------------------------


def test_sqlalchemy_url_type(
    valid_config: DatabaseConfig,
) -> None:
    assert isinstance(valid_config.url, URL)


def test_sqlalchemy_url_components(
    valid_config: DatabaseConfig,
) -> None:
    url = valid_config.url

    assert url.drivername == DATABASE_DRIVER
    assert url.host == valid_config.host
    assert url.port == valid_config.port
    assert url.database == valid_config.database
    assert url.username == valid_config.username
    assert url.password == valid_config.password


def test_password_hidden_from_repr(
    valid_config: DatabaseConfig,
) -> None:
    representation = repr(valid_config)

    assert valid_config.password not in representation
    assert "password=" not in representation


def test_password_hidden_from_safe_url(
    valid_config: DatabaseConfig,
) -> None:
    assert valid_config.password not in valid_config.safe_url
    assert "***" in valid_config.safe_url


def test_safe_url_structure(
    valid_config: DatabaseConfig,
) -> None:
    assert valid_config.safe_url == (
        "postgresql+psycopg://test_user:***@127.0.0.1:5433/test_database"
    )


def test_password_hidden_from_url_repr(
    valid_config: DatabaseConfig,
) -> None:
    assert valid_config.password not in repr(valid_config.url)


def test_special_characters_in_password(
    valid_config: DatabaseConfig,
) -> None:
    password = "p@ss:w/ord?#%+$"

    config = replace(
        valid_config,
        password=password,
    )

    assert config.url.password == password

    rendered = config.url.render_as_string(hide_password=False)

    reconstructed = make_url(rendered)

    assert reconstructed.password == password
    assert password not in config.safe_url


def test_special_characters_in_username(
    valid_config: DatabaseConfig,
) -> None:
    username = "user@example"

    config = replace(
        valid_config,
        username=username,
    )

    rendered = config.url.render_as_string(hide_password=False)

    assert make_url(rendered).username == username


def test_ipv6_host(
    valid_config: DatabaseConfig,
) -> None:
    config = replace(
        valid_config,
        host="::1",
    )

    assert config.url.host == "::1"
    assert "[::1]" in config.safe_url


# ---------------------------------------------------------
# Required configuration settings
# ---------------------------------------------------------


def test_require_setting_returns_value() -> None:
    assert (
        require_setting(
            {"POSTGRES_DB": "test_database"},
            "POSTGRES_DB",
        )
        == "test_database"
    )


def test_require_setting_preserves_value() -> None:
    assert (
        require_setting(
            {"POSTGRES_PASSWORD": " secret "},
            "POSTGRES_PASSWORD",
        )
        == " secret "
    )


def test_require_setting_missing_key() -> None:
    with pytest.raises(
        ValueError,
        match="Missing required database setting: POSTGRES_DB",
    ):
        require_setting({}, "POSTGRES_DB")


@pytest.mark.parametrize(
    "value",
    [None, "", " ", "\t", "\n"],
)
def test_require_setting_invalid_value(
    value: str | None,
) -> None:
    with pytest.raises(
        ValueError,
        match="Missing required database setting",
    ):
        require_setting(
            {"POSTGRES_DB": value},
            "POSTGRES_DB",
        )


# ---------------------------------------------------------
# Port parsing
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1", 1),
        ("5432", 5432),
        ("5433", 5433),
        ("65535", 65535),
        ("05433", 5433),
    ],
)
def test_parse_valid_port(
    value: str,
    expected: int,
) -> None:
    assert parse_port(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "abc",
        "5433.0",
        "5e3",
        "+5433",
        "-1",
        " 5433",
        "5433 ",
        "５４３３",
    ],
)
def test_parse_invalid_port_format(
    value: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="port must be an integer",
    ):
        parse_port(value)


@pytest.mark.parametrize(
    "value",
    ["0", "65536", "100000"],
)
def test_parse_invalid_port_range(
    value: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="between 1 and 65535",
    ):
        parse_port(value)


# ---------------------------------------------------------
# Environment file loading
# ---------------------------------------------------------


def test_load_environment_file(
    env_file: Path,
    valid_config: DatabaseConfig,
) -> None:
    config = load_database_config(
        env_file=env_file,
        environ={},
    )

    assert config == valid_config


def test_load_environment_without_file(
    tmp_path: Path,
    valid_environment: dict[str, str],
    valid_config: DatabaseConfig,
) -> None:
    config = load_database_config(
        env_file=tmp_path / "missing.env",
        environ=valid_environment,
    )

    assert config == valid_config


def test_environment_overrides_file(
    env_file: Path,
) -> None:
    config = load_database_config(
        env_file=env_file,
        environ={
            "POSTGRES_HOST": "postgres",
            "POSTGRES_PORT": "5432",
            "POSTGRES_DB": "override_database",
            "POSTGRES_USER": "override_user",
            "POSTGRES_PASSWORD": "override_password",
        },
    )

    assert config.host == "postgres"
    assert config.port == 5432
    assert config.database == "override_database"
    assert config.username == "override_user"
    assert config.password == "override_password"


def test_partial_environment_override(
    env_file: Path,
    valid_config: DatabaseConfig,
) -> None:
    config = load_database_config(
        env_file=env_file,
        environ={"POSTGRES_PORT": "5432"},
    )

    assert config == replace(
        valid_config,
        port=5432,
    )


def test_default_host_and_port(
    tmp_path: Path,
) -> None:
    config = load_database_config(
        env_file=tmp_path / "missing.env",
        environ={
            "POSTGRES_DB": "test_database",
            "POSTGRES_USER": "test_user",
            "POSTGRES_PASSWORD": "test_password",
        },
    )

    assert config.host == DEFAULT_HOST
    assert config.port == DEFAULT_PORT


@pytest.mark.parametrize(
    "setting",
    [
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ],
)
def test_missing_required_environment_setting(
    tmp_path: Path,
    valid_environment: dict[str, str],
    setting: str,
) -> None:
    del valid_environment[setting]

    with pytest.raises(
        ValueError,
        match=f"Missing required database setting: {setting}",
    ):
        load_database_config(
            env_file=tmp_path / "missing.env",
            environ=valid_environment,
        )


@pytest.mark.parametrize(
    "setting",
    [
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ],
)
def test_empty_environment_override(
    env_file: Path,
    setting: str,
) -> None:
    with pytest.raises(
        ValueError,
        match=f"Missing required database setting: {setting}",
    ):
        load_database_config(
            env_file=env_file,
            environ={setting: ""},
        )


def test_invalid_environment_port(
    env_file: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="port must be an integer",
    ):
        load_database_config(
            env_file=env_file,
            environ={"POSTGRES_PORT": "invalid"},
        )


def test_environment_path_is_directory(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        ValueError,
        match="Environment path is not a file",
    ):
        load_database_config(
            env_file=tmp_path,
            environ={},
        )


@pytest.mark.parametrize(
    "setting",
    ["POSTGRES_HOST", "POSTGRES_PORT"],
)
def test_environment_setting_without_value(
    env_file: Path,
    setting: str,
) -> None:
    content = env_file.read_text(encoding="utf-8")

    env_file.write_text(
        content + f"\n{setting}\n",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match=f"Invalid {setting} setting",
    ):
        load_database_config(
            env_file=env_file,
            environ={},
        )


def test_environment_file_comments(
    env_file: Path,
    valid_config: DatabaseConfig,
) -> None:
    content = env_file.read_text(encoding="utf-8")

    env_file.write_text(
        "# Database configuration\n\n" + content,
        encoding="utf-8",
    )

    config = load_database_config(
        env_file=env_file,
        environ={},
    )

    assert config == valid_config


def test_environment_file_quoted_password(
    env_file: Path,
) -> None:
    content = env_file.read_text(encoding="utf-8")

    env_file.write_text(
        content + '\nPOSTGRES_PASSWORD="test password #123"\n',
        encoding="utf-8",
    )

    config = load_database_config(
        env_file=env_file,
        environ={},
    )

    assert config.password == "test password #123"


def test_environment_interpolation_disabled(
    env_file: Path,
) -> None:
    content = env_file.read_text(encoding="utf-8")

    env_file.write_text(
        content + "\nPOSTGRES_PASSWORD=${POSTGRES_USER}\n",
        encoding="utf-8",
    )

    config = load_database_config(
        env_file=env_file,
        environ={},
    )

    assert config.password == "${POSTGRES_USER}"


def test_operating_system_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    valid_environment: dict[str, str],
    valid_config: DatabaseConfig,
) -> None:
    for key, value in valid_environment.items():
        monkeypatch.setenv(key, value)

    config = load_database_config(
        env_file=tmp_path / "missing.env",
    )

    assert config == valid_config


def test_explicit_environment_is_isolated(
    env_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    valid_config: DatabaseConfig,
) -> None:
    monkeypatch.setenv(
        "POSTGRES_PASSWORD",
        "unrelated_system_password",
    )

    config = load_database_config(
        env_file=env_file,
        environ={},
    )

    assert config == valid_config


def test_loading_does_not_modify_environment(
    env_file: Path,
) -> None:
    before = dict(os.environ)

    load_database_config(
        env_file=env_file,
        environ={},
    )

    assert dict(os.environ) == before


def test_loading_does_not_modify_input_mapping(
    tmp_path: Path,
    valid_environment: dict[str, str],
) -> None:
    before = valid_environment.copy()

    load_database_config(
        env_file=tmp_path / "missing.env",
        environ=valid_environment,
    )

    assert valid_environment == before


def test_loading_does_not_modify_environment_file(
    env_file: Path,
) -> None:
    before = env_file.read_bytes()

    load_database_config(
        env_file=env_file,
        environ={},
    )

    assert env_file.read_bytes() == before
