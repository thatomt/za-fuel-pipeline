from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from za_fuel_pipeline.database.config import (
    DatabaseConfig,
    load_database_config,
)

DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 10
DEFAULT_POOL_TIMEOUT = 30
DEFAULT_POOL_RECYCLE = 1800
DEFAULT_CONNECT_TIMEOUT = 10


@dataclass(frozen=True)
class ConnectionOptions:
    """Configuration for database connection pooling."""

    pool_size: int = DEFAULT_POOL_SIZE
    max_overflow: int = DEFAULT_MAX_OVERFLOW
    pool_timeout: int = DEFAULT_POOL_TIMEOUT
    pool_recycle: int = DEFAULT_POOL_RECYCLE
    connect_timeout: int = DEFAULT_CONNECT_TIMEOUT

    def __post_init__(self) -> None:
        """Validate connection options."""

        for name in (
            "pool_size",
            "pool_timeout",
            "pool_recycle",
            "connect_timeout",
        ):
            value = getattr(self, name)

            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer.")

        if type(self.max_overflow) is not int or self.max_overflow < 0:
            raise ValueError("max_overflow must be a non-negative integer.")


@dataclass(frozen=True)
class DatabaseHealth:
    """Result of a successful database health check."""

    database: str
    username: str
    schema: str
    server_version: str
    latency_ms: float


def create_database_engine(
    config: DatabaseConfig | None = None,
    options: ConnectionOptions | None = None,
) -> Engine:
    """Create a configured SQLAlchemy PostgreSQL engine."""

    if config is None:
        config = load_database_config()

    if options is None:
        options = ConnectionOptions()

    return create_engine(
        config.url,
        pool_size=options.pool_size,
        max_overflow=options.max_overflow,
        pool_timeout=options.pool_timeout,
        pool_recycle=options.pool_recycle,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": options.connect_timeout,
        },
        echo=False,
        hide_parameters=True,
    )


@contextmanager
def database_connection(
    engine: Engine,
) -> Iterator[Connection]:
    """Provide a connection with automatic cleanup."""

    with engine.connect() as connection:
        yield connection


@contextmanager
def database_transaction(
    engine: Engine,
) -> Iterator[Connection]:
    """Provide a transaction with automatic commit or rollback."""

    with engine.begin() as connection:
        yield connection


def check_database_health(
    engine: Engine,
) -> DatabaseHealth:
    """Verify connectivity and retrieve database information."""

    started_at = perf_counter()

    with database_connection(engine) as connection:
        result = (
            connection.execute(
                text(
                    """
                SELECT
                    current_database() AS database,
                    current_user AS username,
                    current_schema() AS schema,
                    current_setting(
                        'server_version'
                    ) AS server_version
                """
                )
            )
            .mappings()
            .one()
        )

    latency_ms = (perf_counter() - started_at) * 1000

    return DatabaseHealth(
        database=str(result["database"]),
        username=str(result["username"]),
        schema=str(result["schema"]),
        server_version=str(result["server_version"]),
        latency_ms=round(latency_ms, 3),
    )
