"""Extract raw fuel-price tables from official DMPR PDF documents."""

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pdfplumber

logger = logging.getLogger(__name__)


def extract_fuel_pdf(file_path: Path) -> dict[str, Any]:
    """Extract raw tables and source metadata from a fuel-price PDF."""

    if not file_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {file_path}")

    if file_path.suffix.lower() != ".pdf":
        raise ValueError("Input file must be a PDF document.")

    extracted_tables: list[dict[str, Any]] = []

    with pdfplumber.open(file_path) as pdf:
        total_pages = len(pdf.pages)

        for page_number, page in enumerate(pdf.pages, start=1):
            tables = page.extract_tables()

            for table_number, table in enumerate(tables, start=1):
                extracted_tables.append(
                    {
                        "page_number": page_number,
                        "table_number": table_number,
                        "row_count": len(table),
                        "rows": table,
                    }
                )

                logger.info(
                    "Extracted page %s, table %s: %s rows",
                    page_number,
                    table_number,
                    len(table),
                )

    if not extracted_tables:
        raise ValueError(f"No tables found in {file_path.name}")

    return {
        "source": "DMPR",
        "source_file": file_path.name,
        "total_pages": total_pages,
        "total_tables": len(extracted_tables),
        "tables": extracted_tables,
    }


def save_extracted_data(
    data: dict[str, Any],
    output_path: Path,
) -> None:
    """Save extracted raw tables as a JSON document."""

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)

    logger.info("Extracted data saved to %s", output_path)


def main() -> None:
    """Run the fuel-price PDF extractor from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Extract raw fuel-price tables from a PDF."
    )

    parser.add_argument(
        "input",
        type=Path,
        help="Path to the source PDF.",
    )

    parser.add_argument(
        "output",
        type=Path,
        help="Path to the extracted JSON file.",
    )

    args = parser.parse_args()

    data = extract_fuel_pdf(args.input)
    save_extracted_data(data, args.output)

    logger.info(
        "Extraction complete: %s pages, %s tables",
        data["total_pages"],
        data["total_tables"],
    )


if __name__ == "__main__":
    main()
