import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL

DEFAULT_ENV_FILE = Path(".env")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5433
DATABASE_DRIVER = "postgresql+psycopg"


@dataclass(frozen=True)
class DatabaseConfig:
    """Validated PostgreSQL connection settings."""

    host: str
    port: int
    database: str
    username: str
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        """Validate settings during construction."""

        for name in ("host", "database", "username"):
            value = getattr(self, name)

            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Database {name} must not be empty.")

            if value != value.strip():
                raise ValueError(f"Database {name} contains surrounding whitespace.")

        if type(self.port) is not int:
            raise ValueError("Database port must be an integer.")

        if not 1 <= self.port <= 65535:
            raise ValueError("Database port must be between 1 and 65535.")

        if not isinstance(self.password, str) or not self.password.strip():
            raise ValueError("Database password must not be empty.")

    @property
    def url(self) -> URL:
        """Construct a SQLAlchemy connection URL safely."""

        return URL.create(
            drivername=DATABASE_DRIVER,
            username=self.username,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
        )

    @property
    def safe_url(self) -> str:
        """Return a connection URL with its password hidden."""

        return self.url.render_as_string(hide_password=True)


def require_setting(
    settings: Mapping[str, str | None],
    name: str,
) -> str:
    """Retrieve a required non-empty configuration value."""

    value = settings.get(name)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing required database setting: {name}.")

    return value


def parse_port(value: str) -> int:
    """Convert and validate a PostgreSQL port."""

    if not value.isascii() or not value.isdecimal():
        raise ValueError("Database port must be an integer.")

    port = int(value)

    if not 1 <= port <= 65535:
        raise ValueError("Database port must be between 1 and 65535.")

    return port


def load_database_config(
    env_file: Path = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> DatabaseConfig:
    """Load database settings from a file and environment.

    Environment variables take precedence over values
    defined in the local environment file.
    """

    settings: dict[str, str | None] = {}

    if env_file.exists():
        if not env_file.is_file():
            raise ValueError(f"Environment path is not a file: {env_file}")

        settings.update(
            dotenv_values(
                env_file,
                encoding="utf-8",
                interpolate=False,
            )
        )

    environment = os.environ if environ is None else environ

    settings.update(environment)

    host = settings.get(
        "POSTGRES_HOST",
        DEFAULT_HOST,
    )

    port = settings.get(
        "POSTGRES_PORT",
        str(DEFAULT_PORT),
    )

    if not isinstance(host, str):
        raise ValueError("Invalid POSTGRES_HOST setting.")

    if not isinstance(port, str):
        raise ValueError("Invalid POSTGRES_PORT setting.")

    return DatabaseConfig(
        host=host,
        port=parse_port(port),
        database=require_setting(
            settings,
            "POSTGRES_DB",
        ),
        username=require_setting(
            settings,
            "POSTGRES_USER",
        ),
        password=require_setting(
            settings,
            "POSTGRES_PASSWORD",
        ),
    )
