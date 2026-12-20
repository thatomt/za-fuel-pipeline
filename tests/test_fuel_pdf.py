"""Unit tests for the fuel-price PDF extraction module."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from za_fuel_pipeline.extract.fuel_pdf import (
    extract_fuel_pdf,
    save_extracted_data,
)


def test_extract_missing_file(tmp_path: Path) -> None:
    """Raise an error when the source file does not exist."""

    file_path = tmp_path / "missing.pdf"

    with pytest.raises(FileNotFoundError):
        extract_fuel_pdf(file_path)


def test_extract_invalid_extension(tmp_path: Path) -> None:
    """Reject files that do not have a PDF extension."""

    file_path = tmp_path / "invalid.txt"
    file_path.write_text("Invalid document", encoding="utf-8")

    with pytest.raises(ValueError, match="PDF document"):
        extract_fuel_pdf(file_path)


def test_extract_valid_pdf(tmp_path: Path) -> None:
    """Extract tables and preserve the original cell values."""

    file_path = tmp_path / "fuel_prices.pdf"
    file_path.touch()

    raw_table = [
        ["Month", "Petrol", "Diesel"],
        ["Jan", "1936.00", "1724.68"],
        ["Feb", "1989,00", None],
    ]

    mock_page = MagicMock()
    mock_page.extract_tables.return_value = [raw_table]

    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]

    with patch("za_fuel_pipeline.extract.fuel_pdf.pdfplumber.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_pdf

        result = extract_fuel_pdf(file_path)

    assert result["source"] == "DMPR"
    assert result["source_file"] == "fuel_prices.pdf"
    assert result["total_pages"] == 1
    assert result["total_tables"] == 1

    table = result["tables"][0]

    assert table["page_number"] == 1
    assert table["table_number"] == 1
    assert table["row_count"] == 3
    assert table["rows"] == raw_table


def test_extract_pdf_without_tables(tmp_path: Path) -> None:
    """Raise an error when a PDF contains no extractable tables."""

    file_path = tmp_path / "empty.pdf"
    file_path.touch()

    mock_page = MagicMock()
    mock_page.extract_tables.return_value = []

    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]

    with patch("za_fuel_pipeline.extract.fuel_pdf.pdfplumber.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_pdf

        with pytest.raises(ValueError, match="No tables found"):
            extract_fuel_pdf(file_path)


def test_save_extracted_data(tmp_path: Path) -> None:
    """Save extracted data without changing its contents."""

    data = {
        "source": "DMPR",
        "source_file": "fuel_prices.pdf",
        "total_pages": 1,
        "total_tables": 1,
        "tables": [],
    }

    output_path = tmp_path / "fuel" / "prices.json"

    save_extracted_data(data, output_path)

    assert output_path.is_file()

    saved_data = json.loads(output_path.read_text(encoding="utf-8"))

    assert saved_data == data
