import json
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from za_fuel_pipeline.extract.cpi_excel import (
    METADATA_HEADERS,
    WORKSHEET_NAME,
    extract_cpi_excel,
    main,
    parse_period_header,
    save_extracted_cpi,
    validate_headers,
)
from za_fuel_pipeline.extract.downloader import calculate_checksum

PERIOD_HEADERS = (
    "MO112024",
    "MO122024",
    "MO012025",
)

HEADERS = METADATA_HEADERS + PERIOD_HEADERS

WORKBOOK_NAME = "cpi_history.xlsx"


def make_series(
    series_id: str = "CPS00000",
    category: str = "CPI Headline",
    observations: tuple[Any, ...] = (99.5, 100, 100.8),
) -> tuple[Any, ...]:
    """Create a synthetic CPI series row."""

    return (
        "P0141",
        "Consumer Price Index",
        series_id,
        category,
        "",
        None,
        "All urban areas",
        "Index",
        "Dec 2024 = 100",
        "2008 01",
        "monthly",
        *observations,
    )


def create_archive(
    path: Path,
    rows: list[tuple[Any, ...]],
    headers: tuple[Any, ...] | None = HEADERS,
    sheet_name: str = WORKSHEET_NAME,
) -> Path:
    """Create a ZIP archive containing an Excel workbook."""

    workbook = Workbook()
    sheet = workbook.active

    assert sheet is not None

    sheet.title = sheet_name

    if headers is not None:
        sheet.append(headers)

    for row in rows:
        sheet.append(row)

    buffer = BytesIO()

    try:
        workbook.save(buffer)
    finally:
        workbook.close()

    with ZipFile(path, "w") as archive:
        archive.writestr(
            WORKBOOK_NAME,
            buffer.getvalue(),
        )

    return path


@pytest.fixture
def cpi_archive(tmp_path: Path) -> Path:
    """Create a representative CPI archive."""

    rows = [
        make_series(),
        make_series(
            category="All Items",
        ),
        make_series(
            series_id="CPS01000",
            category="Food and non alcoholic beverages",
            observations=(98.5, 100, None),
        ),
    ]

    return create_archive(
        tmp_path / "cpi_history.zip",
        rows,
    )


@pytest.fixture
def extracted_data(
    cpi_archive: Path,
) -> dict[str, Any]:
    """Extract the representative CPI archive."""

    return extract_cpi_excel(cpi_archive)


# Monthly period parsing


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("MO012008", date(2008, 1, 1)),
        ("MO122024", date(2024, 12, 1)),
        ("MO112026", date(2026, 11, 1)),
        ("MO022025", date(2025, 2, 1)),
    ],
)
def test_parse_valid_period(
    header: str,
    expected: date,
) -> None:
    assert parse_period_header(header) == expected


@pytest.mark.parametrize(
    "header",
    [
        "MO002024",
        "MO132024",
        "MO12024",
        "2024-01",
        "MO010000",
        "INVALID",
    ],
)
def test_parse_invalid_period(header: str) -> None:
    with pytest.raises(ValueError):
        parse_period_header(header)


# Workbook header validation


def test_valid_headers() -> None:
    assert validate_headers(HEADERS) == list(PERIOD_HEADERS)


def test_single_month_header() -> None:
    headers = METADATA_HEADERS + ("MO012025",)

    assert validate_headers(headers) == ["MO012025"]


def test_missing_period_headers() -> None:
    with pytest.raises(
        ValueError,
        match="no monthly observation columns",
    ):
        validate_headers(METADATA_HEADERS)


def test_invalid_metadata_headers() -> None:
    headers = ("INVALID",) + HEADERS[1:]

    with pytest.raises(
        ValueError,
        match="Unexpected CPI metadata headers",
    ):
        validate_headers(headers)


def test_non_string_period_header() -> None:
    headers = METADATA_HEADERS + (202501,)

    with pytest.raises(
        ValueError,
        match="Invalid CPI column header",
    ):
        validate_headers(headers)


def test_duplicate_period_headers() -> None:
    headers = METADATA_HEADERS + (
        "MO012025",
        "MO012025",
    )

    with pytest.raises(
        ValueError,
        match="Duplicate CPI monthly periods",
    ):
        validate_headers(headers)


def test_missing_month_between_periods() -> None:
    headers = METADATA_HEADERS + (
        "MO012025",
        "MO032025",
    )

    with pytest.raises(
        ValueError,
        match="consecutive and chronological",
    ):
        validate_headers(headers)


def test_periods_out_of_order() -> None:
    headers = METADATA_HEADERS + (
        "MO022025",
        "MO012025",
    )

    with pytest.raises(
        ValueError,
        match="consecutive and chronological",
    ):
        validate_headers(headers)


# Successful extraction and lineage


def test_extraction_summary(
    extracted_data: dict[str, Any],
) -> None:
    assert extracted_data["schema_version"] == "1.0"
    assert extracted_data["source"] == ("Statistics South Africa")
    assert extracted_data["total_series"] == 3
    assert extracted_data["unique_series_ids"] == 2
    assert extracted_data["total_periods"] == 3
    assert extracted_data["total_observations"] == 9
    assert extracted_data["populated_observations"] == 8
    assert extracted_data["missing_observations"] == 1


def test_extracted_period_range(
    extracted_data: dict[str, Any],
) -> None:
    assert extracted_data["first_period"] == "2024-11-01"
    assert extracted_data["last_period"] == "2025-01-01"
    assert extracted_data["period_headers"] == list(PERIOD_HEADERS)


def test_extracted_metadata(
    extracted_data: dict[str, Any],
) -> None:
    metadata = extracted_data["series"][0]["metadata"]

    assert extracted_data["metadata_headers"] == list(METADATA_HEADERS)

    assert metadata["H01"] == "P0141"
    assert metadata["H02"] == "Consumer Price Index"
    assert metadata["H03"] == "CPS00000"
    assert metadata["H04"] == "CPI Headline"
    assert metadata["H13"] == "All urban areas"
    assert metadata["H17"] == "Index"
    assert metadata["H18"] == "Dec 2024 = 100"
    assert metadata["H24"] == "2008 01"
    assert metadata["H25"] == "monthly"


def test_extracted_observations(
    extracted_data: dict[str, Any],
) -> None:
    assert extracted_data["series"][0]["observations"] == [
        99.5,
        100,
        100.8,
    ]


def test_duplicate_series_preserved(
    extracted_data: dict[str, Any],
) -> None:
    assert extracted_data["duplicate_series_ids"] == {"CPS00000": 2}

    first = extracted_data["series"][0]
    second = extracted_data["series"][1]

    assert first["metadata"]["H03"] == (second["metadata"]["H03"])

    assert first["metadata"]["H04"] == "CPI Headline"
    assert second["metadata"]["H04"] == "All Items"

    assert first["observations"] == second["observations"]

    assert first["source_row"] == 2
    assert second["source_row"] == 3


def test_missing_observation_preserved(
    extracted_data: dict[str, Any],
) -> None:
    observations = extracted_data["series"][2]["observations"]

    assert observations == [98.5, 100, None]


def test_source_lineage(
    cpi_archive: Path,
    extracted_data: dict[str, Any],
) -> None:
    assert extracted_data["source_file"] == (cpi_archive.name)

    assert extracted_data["source_sha256"] == (calculate_checksum(cpi_archive))

    assert extracted_data["workbook_name"] == (WORKBOOK_NAME)

    assert extracted_data["worksheet_name"] == (WORKSHEET_NAME)

    assert [row["source_row"] for row in extracted_data["series"]] == [2, 3, 4]


def test_blank_rows_preserve_lineage(
    tmp_path: Path,
) -> None:
    archive = create_archive(
        tmp_path / "blank_rows.zip",
        [
            make_series(),
            (None,) * len(HEADERS),
            make_series(
                series_id="CPS01000",
                category="Food",
            ),
        ],
    )

    data = extract_cpi_excel(archive)

    assert data["total_series"] == 2

    assert [row["source_row"] for row in data["series"]] == [2, 4]


# Invalid workbook and archive handling


def test_missing_archive(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        extract_cpi_excel(tmp_path / "missing.zip")


def test_invalid_archive(tmp_path: Path) -> None:
    path = tmp_path / "invalid.zip"
    path.write_bytes(b"Not a ZIP archive")

    with pytest.raises(
        ValueError,
        match="Invalid ZIP",
    ):
        extract_cpi_excel(path)


def test_archive_without_workbook(
    tmp_path: Path,
) -> None:
    path = tmp_path / "no_workbook.zip"

    with ZipFile(path, "w") as archive:
        archive.writestr(
            "data.csv",
            "month,index\n2025-01,100",
        )

    with pytest.raises(
        ValueError,
        match="Expected exactly one XLSX workbook",
    ):
        extract_cpi_excel(path)


def test_archive_with_multiple_workbooks(
    tmp_path: Path,
    cpi_archive: Path,
) -> None:
    path = tmp_path / "multiple.zip"

    with ZipFile(cpi_archive) as original:
        content = original.read(WORKBOOK_NAME)

    with ZipFile(path, "w") as archive:
        archive.writestr("first.xlsx", content)
        archive.writestr("second.xlsx", content)

    with pytest.raises(
        ValueError,
        match="Expected exactly one XLSX workbook",
    ):
        extract_cpi_excel(path)


def test_missing_worksheet(tmp_path: Path) -> None:
    path = create_archive(
        tmp_path / "wrong_sheet.zip",
        [make_series()],
        sheet_name="Incorrect worksheet",
    )

    with pytest.raises(
        ValueError,
        match="Required worksheet not found",
    ):
        extract_cpi_excel(path)


def test_workbook_without_series(
    tmp_path: Path,
) -> None:
    path = create_archive(
        tmp_path / "no_series.zip",
        [],
    )

    with pytest.raises(
        ValueError,
        match="contains no series",
    ):
        extract_cpi_excel(path)


def test_missing_series_identifier(
    tmp_path: Path,
) -> None:
    path = create_archive(
        tmp_path / "missing_id.zip",
        [make_series(series_id="")],
    )

    with pytest.raises(
        ValueError,
        match="Missing series identifier",
    ):
        extract_cpi_excel(path)


def test_invalid_workbook_content(
    tmp_path: Path,
) -> None:
    path = tmp_path / "invalid_workbook.zip"

    with ZipFile(path, "w") as archive:
        archive.writestr(
            WORKBOOK_NAME,
            b"Invalid Excel workbook",
        )

    from zipfile import BadZipFile

    with pytest.raises(BadZipFile):
        extract_cpi_excel(path)


# JSON output and atomic writes


def test_save_extracted_json(
    tmp_path: Path,
    extracted_data: dict[str, Any],
) -> None:
    output = tmp_path / "extracted.json"

    result = save_extracted_cpi(
        extracted_data,
        output,
    )

    assert result == output
    assert output.is_file()

    restored = json.loads(output.read_text(encoding="utf-8"))

    assert restored == extracted_data


def test_output_directory_created(
    tmp_path: Path,
    extracted_data: dict[str, Any],
) -> None:
    output = tmp_path / "bronze" / "inflation" / "extracted.json"

    save_extracted_cpi(
        extracted_data,
        output,
    )

    assert output.is_file()


def test_invalid_output_extension(
    tmp_path: Path,
    extracted_data: dict[str, Any],
) -> None:
    with pytest.raises(
        ValueError,
        match="must be a JSON file",
    ):
        save_extracted_cpi(
            extracted_data,
            tmp_path / "extracted.csv",
        )


def test_successful_output_replacement(
    tmp_path: Path,
    extracted_data: dict[str, Any],
) -> None:
    output = tmp_path / "extracted.json"
    output.write_text("old content", encoding="utf-8")

    save_extracted_cpi(
        extracted_data,
        output,
    )

    restored = json.loads(output.read_text(encoding="utf-8"))

    assert restored == extracted_data


def test_failed_write_preserves_output(
    tmp_path: Path,
) -> None:
    output = tmp_path / "extracted.json"
    output.write_text("original", encoding="utf-8")

    with pytest.raises(ValueError):
        save_extracted_cpi(
            {"invalid": float("nan")},
            output,
        )

    assert output.read_text(encoding="utf-8") == "original"

    assert list(tmp_path.iterdir()) == [output]


def test_failed_replacement_cleans_temporary_file(
    tmp_path: Path,
    extracted_data: dict[str, Any],
) -> None:
    output = tmp_path / "extracted.json"
    output.write_text("original", encoding="utf-8")

    existing_files = set(tmp_path.iterdir())

    with patch.object(
        Path,
        "replace",
        side_effect=OSError("Replacement failed"),
    ):
        with pytest.raises(
            OSError,
            match="Replacement failed",
        ):
            save_extracted_cpi(
                extracted_data,
                output,
            )

    assert output.read_text(encoding="utf-8") == "original"

    assert set(tmp_path.iterdir()) == existing_files


# Command-line interface


def test_cli_help(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        ["cpi_excel", "--help"],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 0

    output = capsys.readouterr().out

    assert "input" in output
    assert "output" in output


def test_cli_success(
    tmp_path: Path,
    cpi_archive: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "extracted.json"

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_excel",
            str(cpi_archive),
            str(output),
        ],
    )

    assert main() == 0
    assert output.is_file()

    summary = capsys.readouterr().out

    assert "CPI EXTRACTION SUMMARY" in summary
    assert "Series rows: 3" in summary
    assert "Monthly periods: 3" in summary


def test_cli_missing_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "extracted.json"

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_excel",
            str(tmp_path / "missing.zip"),
            str(output),
        ],
    )

    assert main() == 1
    assert not output.exists()


def test_cli_invalid_output(
    tmp_path: Path,
    cpi_archive: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "extracted.csv"

    monkeypatch.setattr(
        "sys.argv",
        [
            "cpi_excel",
            str(cpi_archive),
            str(output),
        ],
    )

    assert main() == 1
    assert not output.exists()
