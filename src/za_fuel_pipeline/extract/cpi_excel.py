import argparse
import json
import logging
import re
from collections import Counter
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import load_workbook

from za_fuel_pipeline.extract.archive import validate_zip
from za_fuel_pipeline.extract.downloader import calculate_checksum

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"
WORKSHEET_NAME = "Excel table from 2008"

METADATA_HEADERS = (
    "H01",
    "H02",
    "H03",
    "H04",
    "H05",
    "H06",
    "H13",
    "H17",
    "H18",
    "H24",
    "H25",
)

PERIOD_PATTERN = re.compile(r"MO(\d{2})(\d{4})")


def parse_period_header(header: str) -> date:
    """Convert a Stats SA monthly header to a date."""

    match = PERIOD_PATTERN.fullmatch(header)

    if match is None:
        raise ValueError(f"Invalid CPI period header: {header!r}")

    month = int(match.group(1))
    year = int(match.group(2))

    return date(year, month, 1)


def validate_headers(
    headers: tuple[Any, ...],
) -> list[str]:
    """Validate metadata and chronological monthly headers."""

    metadata_count = len(METADATA_HEADERS)

    if len(headers) <= metadata_count:
        raise ValueError("Workbook contains no monthly observation columns.")

    if headers[:metadata_count] != METADATA_HEADERS:
        raise ValueError("Unexpected CPI metadata headers.")

    period_headers: list[str] = []
    periods: list[date] = []

    for header in headers[metadata_count:]:
        if not isinstance(header, str):
            raise ValueError(f"Invalid CPI column header: {header!r}")

        period_headers.append(header)
        periods.append(parse_period_header(header))

    if len(periods) != len(set(periods)):
        raise ValueError("Duplicate CPI monthly periods detected.")

    for previous, current in zip(
        periods,
        periods[1:],
        strict=False,
    ):
        difference = (
            (current.year - previous.year) * 12 + current.month - previous.month
        )

        if difference != 1:
            raise ValueError(
                "CPI monthly periods must be consecutive and chronological."
            )

    return period_headers


def extract_cpi_excel(
    archive_path: Path,
) -> dict[str, Any]:
    """Extract all CPI series from a validated ZIP archive."""

    validate_zip(archive_path)

    source_checksum = calculate_checksum(archive_path)

    with ZipFile(archive_path) as archive:
        members = [
            member
            for member in archive.infolist()
            if not member.is_dir() and member.filename.lower().endswith(".xlsx")
        ]

        if len(members) != 1:
            raise ValueError(
                "Expected exactly one XLSX workbook "
                f"in the CPI archive, found {len(members)}."
            )

        workbook_name = members[0].filename
        workbook_bytes = archive.read(members[0])

    workbook = load_workbook(
        BytesIO(workbook_bytes),
        read_only=True,
        data_only=True,
    )

    try:
        if WORKSHEET_NAME not in workbook.sheetnames:
            raise ValueError(f"Required worksheet not found: {WORKSHEET_NAME}")

        sheet = workbook[WORKSHEET_NAME]
        rows = sheet.iter_rows(values_only=True)

        headers = next(rows, None)

        if headers is None:
            raise ValueError("CPI worksheet is empty.")

        period_headers = validate_headers(headers)

        metadata_count = len(METADATA_HEADERS)
        expected_columns = len(headers)

        series: list[dict[str, Any]] = []
        series_counts: Counter[str] = Counter()

        populated_observations = 0
        missing_observations = 0

        for row_number, row in enumerate(rows, start=2):
            if all(value is None for value in row):
                continue

            if len(row) != expected_columns:
                raise ValueError(f"Unexpected column count in row {row_number}.")

            metadata = dict(
                zip(
                    METADATA_HEADERS,
                    row[:metadata_count],
                    strict=True,
                )
            )

            series_id = metadata["H03"]

            if not isinstance(series_id, str) or not series_id.strip():
                raise ValueError(f"Missing series identifier in row {row_number}.")

            observations = list(row[metadata_count:])

            available = sum(value is not None and value != "" for value in observations)

            missing = len(observations) - available

            populated_observations += available
            missing_observations += missing

            series_counts[series_id] += 1

            series.append(
                {
                    "source_row": row_number,
                    "metadata": metadata,
                    "observations": observations,
                }
            )

        if not series:
            raise ValueError("CPI worksheet contains no series.")

        duplicate_ids = {
            series_id: count
            for series_id, count in sorted(series_counts.items())
            if count > 1
        }

        result = {
            "schema_version": SCHEMA_VERSION,
            "source": "Statistics South Africa",
            "source_file": archive_path.name,
            "source_sha256": source_checksum,
            "workbook_name": workbook_name,
            "worksheet_name": WORKSHEET_NAME,
            "metadata_headers": list(METADATA_HEADERS),
            "period_headers": period_headers,
            "first_period": parse_period_header(period_headers[0]).isoformat(),
            "last_period": parse_period_header(period_headers[-1]).isoformat(),
            "total_series": len(series),
            "unique_series_ids": len(series_counts),
            "duplicate_series_ids": duplicate_ids,
            "total_periods": len(period_headers),
            "total_observations": (len(series) * len(period_headers)),
            "populated_observations": populated_observations,
            "missing_observations": missing_observations,
            "series": series,
        }

        logger.info(
            "Extracted %s CPI series across %s monthly periods",
            len(series),
            len(period_headers),
        )

        return result

    finally:
        workbook.close()


def save_extracted_cpi(
    data: dict[str, Any],
    output_path: Path,
) -> Path:
    """Save extracted CPI data using atomic file replacement."""

    if output_path.suffix.lower() != ".json":
        raise ValueError("CPI extraction output must be a JSON file.")

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = output_path.with_name(f".{output_path.name}.{uuid4().hex}.part")

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                data,
                file,
                indent=4,
                ensure_ascii=False,
                allow_nan=False,
            )

            file.write("\n")

        temporary_path.replace(output_path)

    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    logger.info(
        "Extracted CPI data saved to %s",
        output_path,
    )

    return output_path


def main() -> int:
    """Run CPI workbook extraction from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Extract historical Stats SA CPI data."
    )

    parser.add_argument(
        "input",
        type=Path,
        help="Path to the CPI ZIP archive.",
    )

    parser.add_argument(
        "output",
        type=Path,
        help="Path to the extracted JSON file.",
    )

    args = parser.parse_args()

    try:
        data = extract_cpi_excel(args.input)

        save_extracted_cpi(
            data,
            args.output,
        )

    except Exception as exc:
        logger.error(
            "CPI extraction failed: %s",
            exc,
        )

        return 1

    print("CPI EXTRACTION SUMMARY")
    print("=" * 60)
    print(f"Series rows: {data['total_series']}")
    print(f"Unique series IDs: {data['unique_series_ids']}")
    print(f"Monthly periods: {data['total_periods']}")
    print(f"First period: {data['first_period']}")
    print(f"Last period: {data['last_period']}")
    print(f"Total observations: {data['total_observations']}")
    print(f"Populated: {data['populated_observations']}")
    print(f"Missing: {data['missing_observations']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
