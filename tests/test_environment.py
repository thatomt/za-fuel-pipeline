import importlib
import sys

import pandas as pd
import pytest


def test_python_version() -> None:
    assert sys.version_info >= (3, 14)


@pytest.mark.parametrize(
    "module_name",
    [
        "za_fuel_pipeline",
        "pandas",
        "requests",
        "openpyxl",
        "bs4",
        "dotenv",
        "sqlalchemy",
        "psycopg",
        "pyarrow",
        "pdfplumber",
    ],
)
def test_dependency_import(module_name: str) -> None:
    module = importlib.import_module(module_name)

    assert module is not None


def test_parquet_roundtrip(tmp_path) -> None:
    original = pd.DataFrame(
        {
            "value": [10, 20, 30],
        }
    )

    file_path = tmp_path / "test.parquet"

    original.to_parquet(file_path, index=False)

    restored = pd.read_parquet(file_path)

    pd.testing.assert_frame_equal(original, restored)
