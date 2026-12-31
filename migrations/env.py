import logging
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool, text

from za_fuel_pipeline.database.migration_config import (
    load_migration_database_config,
    resolve_migration_target,
    verify_migration_database_identity,
)
from za_fuel_pipeline.database.schema import metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(
        config.config_file_name,
        disable_existing_loggers=False,
    )

logger = logging.getLogger("alembic.env")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

# Shared metadata containing the dimensional database schema.
target_metadata = metadata


def run_migrations_offline() -> None:
    """Generate PostgreSQL migration SQL without connecting."""

    target = resolve_migration_target(context.get_x_argument(as_dictionary=True))

    database_config = load_migration_database_config(
        target,
        env_file=ENV_FILE,
    )

    logger.info(
        "Generating offline migration SQL for target: %s",
        target,
    )

    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        transactional_ddl=True,
    )

    logger.info(
        "Offline migration database: %s",
        database_config.database,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Execute migrations against a verified PostgreSQL database."""

    target = resolve_migration_target(context.get_x_argument(as_dictionary=True))

    database_config = load_migration_database_config(
        target,
        env_file=ENV_FILE,
    )

    logger.info("Selected migration target: %s", target)
    logger.info("Database connection: %s", database_config.safe_url)

    engine = create_engine(
        database_config.url,
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 10},
        echo=False,
        hide_parameters=True,
    )

    try:
        with engine.connect() as connection:
            actual_database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            verify_migration_database_identity(
                actual_database,
                target,
            )

            # End the implicit transaction created by the identity query.
            # Alembic must manage its own migration transaction.
            connection.rollback()

            logger.info(
                "Verified migration database: %s",
                actual_database,
            )

            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
                transactional_ddl=True,
            )

            with context.begin_transaction():
                context.run_migrations()

    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
