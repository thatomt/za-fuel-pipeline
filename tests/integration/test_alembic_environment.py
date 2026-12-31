import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import Engine

from za_fuel_pipeline.database.connection import database_connection
from za_fuel_pipeline.database.test_config import TEST_DATABASE_NAME

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("postgres_available"),
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_CONFIG = PROJECT_ROOT / "alembic.ini"
MIGRATIONS_DIR = PROJECT_ROOT / "migrations"


def run_alembic(
    *arguments: str,
    config_path: Path = ALEMBIC_CONFIG,
) -> subprocess.CompletedProcess[str]:
    """Execute Alembic using the active Python environment."""

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(config_path),
            *arguments,
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )


@pytest.fixture
def isolated_migrations(tmp_path: Path) -> Path:
    """Create an isolated migration environment for revision generation."""

    config_path = tmp_path / "alembic.ini"

    shutil.copy2(ALEMBIC_CONFIG, config_path)

    shutil.copytree(
        MIGRATIONS_DIR,
        tmp_path / "migrations",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    # Keep temporary revision generation independent of real revisions.
    versions_dir = tmp_path / "migrations" / "versions"

    for revision_file in versions_dir.glob("*.py"):
        revision_file.unlink()

    return config_path


# Configuration and directory checks


def test_alembic_configuration_exists() -> None:
    assert ALEMBIC_CONFIG.is_file()


def test_migration_environment_exists() -> None:
    assert (MIGRATIONS_DIR / "env.py").is_file()


def test_migration_template_exists() -> None:
    assert (MIGRATIONS_DIR / "script.py.mako").is_file()


def test_migration_versions_directory_exists() -> None:
    assert (MIGRATIONS_DIR / "versions").is_dir()


def test_migration_documentation_exists() -> None:
    assert (MIGRATIONS_DIR / "README.md").is_file()


def test_configuration_has_no_database_url() -> None:
    config = Config(str(ALEMBIC_CONFIG))

    assert config.get_main_option("sqlalchemy.url") is None


def test_migration_script_directory_resolves() -> None:
    config = Config(str(ALEMBIC_CONFIG))
    scripts = ScriptDirectory.from_config(config)

    assert Path(scripts.dir).resolve() == MIGRATIONS_DIR.resolve()


# CLI availability


def test_alembic_cli_available() -> None:
    result = run_alembic("--version")

    assert result.returncode == 0, result.stderr
    assert "alembic" in result.stdout.lower()


def test_alembic_heads_command() -> None:
    result = run_alembic("heads")

    assert result.returncode == 0, result.stderr


def test_alembic_history_command() -> None:
    result = run_alembic("history")

    assert result.returncode == 0, result.stderr


# Migration target safety


def test_missing_target_is_rejected() -> None:
    result = run_alembic("current")

    assert result.returncode != 0
    assert "An explicit migration target is required" in result.stderr


@pytest.mark.parametrize(
    "target",
    [
        "production",
        "staging",
        "unknown",
        "TEST",
        "dev",
    ],
)
def test_invalid_migration_targets_are_rejected(
    target: str,
) -> None:
    result = run_alembic(
        "-x",
        f"target={target}",
        "current",
    )

    assert result.returncode != 0
    assert "Invalid migration target" in result.stderr


def test_blank_migration_target_is_rejected() -> None:
    result = run_alembic(
        "-x",
        "target=",
        "current",
    )

    assert result.returncode != 0
    assert "An explicit migration target is required" in result.stderr


def test_unrelated_argument_does_not_supply_target() -> None:
    result = run_alembic(
        "-x",
        "database=test",
        "current",
    )

    assert result.returncode != 0
    assert "An explicit migration target is required" in result.stderr


# Live PostgreSQL verification


def test_alembic_connects_to_test_database() -> None:
    result = run_alembic(
        "-x",
        "target=test",
        "current",
    )

    assert result.returncode == 0, result.stderr
    assert "Selected migration target: test" in result.stderr
    assert f"Verified migration database: {TEST_DATABASE_NAME}" in result.stderr


def test_alembic_uses_postgresql_dialect() -> None:
    result = run_alembic(
        "-x",
        "target=test",
        "current",
    )

    assert result.returncode == 0, result.stderr
    assert "PostgresqlImpl" in result.stderr


def test_alembic_uses_transactional_ddl() -> None:
    result = run_alembic(
        "-x",
        "target=test",
        "current",
    )

    assert result.returncode == 0, result.stderr
    assert "transactional DDL" in result.stderr


def test_alembic_masks_database_password(
    postgres_engine: Engine,
) -> None:
    result = run_alembic(
        "-x",
        "target=test",
        "current",
    )

    assert result.returncode == 0, result.stderr

    password = postgres_engine.url.password

    assert password
    assert password not in result.stdout
    assert password not in result.stderr
    assert "***" in result.stderr


def test_current_command_preserves_database_tables(
    postgres_engine: Engine,
) -> None:
    query = text(
        """
        SELECT schemaname, tablename
        FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY schemaname, tablename
        """
    )

    with database_connection(postgres_engine) as connection:
        before = connection.execute(query).all()

    result = run_alembic(
        "-x",
        "target=test",
        "current",
    )

    assert result.returncode == 0, result.stderr

    with database_connection(postgres_engine) as connection:
        after = connection.execute(query).all()

    assert before == after


def test_repeated_current_commands_succeed() -> None:
    for _ in range(3):
        result = run_alembic(
            "-x",
            "target=test",
            "current",
        )

        assert result.returncode == 0, result.stderr


# Isolated revision generation


def test_generate_migration_revision(
    isolated_migrations: Path,
) -> None:
    result = run_alembic(
        "revision",
        "--rev-id",
        "integration_check",
        "-m",
        "verify migration generation",
        config_path=isolated_migrations,
    )

    assert result.returncode == 0, result.stderr

    versions_dir = isolated_migrations.parent / "migrations" / "versions"

    generated = list(versions_dir.glob("*integration_check*.py"))

    assert len(generated) == 1

    source = generated[0].read_text(encoding="utf-8")

    compile(source, str(generated[0]), "exec")

    tree = ast.parse(source)

    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}

    assert "upgrade" in functions
    assert "downgrade" in functions


def test_generated_revision_is_recognised(
    isolated_migrations: Path,
) -> None:
    result = run_alembic(
        "revision",
        "--rev-id",
        "integration_check",
        "-m",
        "verify revision recognition",
        config_path=isolated_migrations,
    )

    assert result.returncode == 0, result.stderr

    config = Config(str(isolated_migrations))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_heads() == ["integration_check"]

    revision = scripts.get_revision("integration_check")

    assert revision is not None
    assert revision.revision == "integration_check"
    assert revision.down_revision is None
    assert callable(revision.module.upgrade)
    assert callable(revision.module.downgrade)


def test_generated_revision_filename(
    isolated_migrations: Path,
) -> None:
    result = run_alembic(
        "revision",
        "--rev-id",
        "filename_check",
        "-m",
        "verify filename",
        config_path=isolated_migrations,
    )

    assert result.returncode == 0, result.stderr

    versions_dir = isolated_migrations.parent / "migrations" / "versions"

    generated = list(versions_dir.glob("*filename_check*.py"))

    assert len(generated) == 1

    filename = generated[0].name
    date_prefix = filename.split("_")[0]

    assert len(date_prefix) == 8
    assert date_prefix.isdigit()
    assert filename.endswith("_verify_filename.py")


def test_revision_generation_preserves_real_history(
    isolated_migrations: Path,
) -> None:
    config = Config(str(ALEMBIC_CONFIG))
    before = ScriptDirectory.from_config(config).get_heads()

    result = run_alembic(
        "revision",
        "--rev-id",
        "isolated_check",
        "-m",
        "verify revision isolation",
        config_path=isolated_migrations,
    )

    assert result.returncode == 0, result.stderr

    after = ScriptDirectory.from_config(config).get_heads()

    assert before == after


# Offline migration SQL generation


def test_offline_sql_requires_explicit_target() -> None:
    result = run_alembic(
        "upgrade",
        "head",
        "--sql",
    )

    assert result.returncode != 0
    assert "An explicit migration target is required" in result.stderr


def test_offline_sql_rejects_invalid_target() -> None:
    result = run_alembic(
        "-x",
        "target=production",
        "upgrade",
        "head",
        "--sql",
    )

    assert result.returncode != 0
    assert "Invalid migration target" in result.stderr


def test_offline_sql_generation_succeeds() -> None:
    result = run_alembic(
        "-x",
        "target=test",
        "upgrade",
        "head",
        "--sql",
    )

    assert result.returncode == 0, result.stderr
    assert "Generating offline migration SQL" in result.stderr
    assert "PostgresqlImpl" in result.stderr


def test_offline_sql_does_not_change_database(
    postgres_engine: Engine,
) -> None:
    query = text(
        """
        SELECT schemaname, tablename
        FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY schemaname, tablename
        """
    )

    with database_connection(postgres_engine) as connection:
        before = connection.execute(query).all()

    result = run_alembic(
        "-x",
        "target=test",
        "upgrade",
        "head",
        "--sql",
    )

    assert result.returncode == 0, result.stderr

    with database_connection(postgres_engine) as connection:
        after = connection.execute(query).all()

    assert before == after
