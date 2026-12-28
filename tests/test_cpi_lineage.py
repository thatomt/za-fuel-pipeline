import json
from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from za_fuel_pipeline.extract.cpi_excel import (
    METADATA_HEADERS,
    WORKSHEET_NAME,
    extract_cpi_excel,
)
from za_fuel_pipeline.extract.downloader import (
    calculate_checksum,
    save_metadata,
)
from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
)
from za_fuel_pipeline.transform.cpi_transform import (
    transform_cpi_observations,
)
from za_fuel_pipeline.validation.cpi_lineage import (
    CpiLineageIssue,
    CpiLineageReport,
    build_expected_source_rows,
    build_period_lookup,
    build_source_row_lookup,
    create_lineage_issue,
    enforce_cpi_lineage,
    load_bronze_cpi,
    normalise_extracted_numbers,
    reconcile_bronze_extraction,
    reconcile_cpi_lineage,
    reconcile_observation,
    validate_bronze_lineage,
)


@pytest.fixture
def registry() -> CpiSeriesRegistry:
    """Create a synthetic CPI registry."""

    return CpiSeriesRegistry(
        schema_version="1.0",
        dataset="inflation",
        provider="Statistics South Africa",
        publication_code="P0141",
        country="South Africa",
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        series=(
            CpiSeries(
                series_id="headline_cpi",
                source_series_id="CPS00000",
                source_category="CPI Headline",
                name="Headline CPI",
                group="headline",
            ),
            CpiSeries(
                series_id="fuel",
                source_series_id="CPS07221",
                source_category="Fuel",
                name="Fuel",
                group="transport",
            ),
        ),
    )


@pytest.fixture
def source() -> DatasetSource:
    """Create a registered test source."""

    return DatasetSource(
        id="cpi_history_test",
        year=2025,
        url="https://www.statssa.gov.za/test.zip",
        filename="cpi_history_test.zip",
        format="zip",
    )


@pytest.fixture
def archive_path(
    tmp_path: Path,
    source: DatasetSource,
) -> Path:
    """Create an actual Excel workbook inside a ZIP archive."""

    workbook = Workbook()

    worksheet = workbook.active
    assert worksheet is not None

    worksheet.title = WORKSHEET_NAME

    worksheet.append(
        [
            *METADATA_HEADERS,
            "MO112024",
            "MO122024",
            "MO012025",
        ]
    )

    worksheet.append(
        [
            "P0141",
            "Consumer Price Index",
            "CPS00000",
            "CPI Headline",
            None,
            None,
            "All urban areas",
            "Index",
            "Dec 2024 = 100",
            "2024 11",
            "monthly",
            99.5,
            100,
            101.2,
        ]
    )

    # Duplicate source ID with a different category.
    worksheet.append(
        [
            "P0141",
            "Consumer Price Index",
            "CPS00000",
            "All Items",
            None,
            None,
            "All urban areas",
            "Index",
            "Dec 2024 = 100",
            "2024 11",
            "monthly",
            99.5,
            100,
            101.2,
        ]
    )

    worksheet.append(
        [
            "P0141",
            "Consumer Price Index",
            "CPS07221",
            "Fuel",
            None,
            None,
            "All urban areas",
            "Index",
            "Dec 2024 = 100",
            "2024 11",
            "monthly",
            98.7,
            100,
            103.5,
        ]
    )

    buffer = BytesIO()

    workbook.save(buffer)
    workbook.close()

    path = tmp_path / source.filename

    with ZipFile(path, "w") as archive:
        archive.writestr(
            "CPI history.xlsx",
            buffer.getvalue(),
        )

    return path


@pytest.fixture
def metadata(
    archive_path: Path,
    source: DatasetSource,
) -> dict[str, Any]:
    """Create valid archive acquisition metadata."""

    data = {
        "dataset_id": source.id,
        "year": source.year,
        "source_url": source.url,
        "filename": source.filename,
        "source_group": "inflation",
        "format": "zip",
        "file_size_bytes": archive_path.stat().st_size,
        "sha256": calculate_checksum(archive_path),
        "processed_at": "2025-01-01T00:00:00+00:00",
        "downloaded": False,
        "acquisition_method": "local_reuse",
        "validation_status": "passed",
        "checksum_algorithm": "SHA-256",
    }

    save_metadata(data, archive_path)

    return data


@pytest.fixture
def bronze_path(
    archive_path: Path,
    source: DatasetSource,
    metadata: dict[str, Any],
) -> Path:
    """Extract the workbook and persist its Bronze dataset."""

    data = extract_cpi_excel(archive_path)

    data.update(
        {
            "dataset_id": source.id,
            "year": source.year,
            "source_group": "inflation",
            "source_url": source.url,
            "acquisition_method": metadata["acquisition_method"],
            "source_file_size_bytes": metadata["file_size_bytes"],
        }
    )

    path = archive_path.with_suffix(".json")

    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    return path


@pytest.fixture
def bronze_data(
    bronze_path: Path,
) -> dict[str, Any]:
    """Load the synthetic Bronze dataset."""

    return load_bronze_cpi(bronze_path)


@pytest.fixture
def observations(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> list[CpiObservation]:
    """Transform the synthetic source into Silver observations."""

    return transform_cpi_observations(
        bronze_data,
        registry,
    )


@pytest.fixture
def target(
    observations: list[CpiObservation],
) -> CpiObservation:
    """Select the first headline CPI observation."""

    return next(record for record in observations if record.series_id == "headline_cpi")


def reconcile_record(
    record: CpiObservation,
    data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> list[CpiLineageIssue]:
    """Reconcile a record using lookups from the test dataset."""

    return reconcile_observation(
        record,
        data,
        build_source_row_lookup(data),
        build_period_lookup(data),
        build_expected_source_rows(data, registry),
    )


# Report models


def test_create_lineage_issue(
    target: CpiObservation,
) -> None:
    issue = create_lineage_issue(
        target,
        "test_rule",
        "Test message.",
    )

    assert issue.rule == "test_rule"
    assert issue.message == "Test message."
    assert issue.observation_date == target.observation_date
    assert issue.series_id == target.series_id


def test_successful_report() -> None:
    report = CpiLineageReport(
        dataset_id="test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=10,
        reconciled_records=10,
        issues=(),
    )

    assert report.passed is True
    assert report.error_count == 0
    assert report.reconciliation_percentage == 100.0


def test_failed_report() -> None:
    report = CpiLineageReport(
        dataset_id="test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=10,
        reconciled_records=9,
        issues=(
            CpiLineageIssue(
                rule="test_error",
                message="Error.",
            ),
        ),
    )

    assert report.passed is False
    assert report.error_count == 1
    assert report.reconciliation_percentage == 90.0


def test_empty_report() -> None:
    report = CpiLineageReport(
        dataset_id="test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=0,
        reconciled_records=0,
        issues=(),
    )

    assert report.passed is False
    assert report.reconciliation_percentage == 0.0


@pytest.mark.parametrize(
    "field",
    ["archive_verified", "bronze_verified"],
)
def test_unverified_report(field: str) -> None:
    report = CpiLineageReport(
        dataset_id="test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=1,
        reconciled_records=1,
        issues=(),
    )

    changes: dict[str, Any] = {field: False}

    assert replace(report, **changes).passed is False


# Bronze JSON loading


def test_load_bronze_dataset(
    bronze_data: dict[str, Any],
) -> None:
    assert bronze_data["total_series"] == 3
    assert bronze_data["unique_series_ids"] == 2
    assert bronze_data["total_periods"] == 3

    value = bronze_data["series"][0]["observations"][0]

    assert isinstance(value, Decimal)
    assert value == Decimal("99.5")


def test_missing_bronze_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_bronze_cpi(tmp_path / "missing.json")


def test_invalid_bronze_json(tmp_path: Path) -> None:
    path = tmp_path / "invalid.json"

    path.write_text(
        "{invalid",
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        load_bronze_cpi(path)


@pytest.mark.parametrize(
    "value",
    [None, [], "invalid", 100],
)
def test_bronze_requires_object(
    tmp_path: Path,
    value: Any,
) -> None:
    path = tmp_path / "invalid.json"

    path.write_text(
        json.dumps(value),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="must be a JSON object",
    ):
        load_bronze_cpi(path)


# Numerical normalisation


def test_normalise_float() -> None:
    result = normalise_extracted_numbers(99.5)

    assert isinstance(result, Decimal)
    assert result == Decimal("99.5")


def test_normalise_nested_numbers() -> None:
    data = {
        "values": [
            99.5,
            100,
            {
                "index": 101.2,
                "label": "CPI",
            },
            None,
        ]
    }

    result = normalise_extracted_numbers(data)

    assert result == {
        "values": [
            Decimal("99.5"),
            100,
            {
                "index": Decimal("101.2"),
                "label": "CPI",
            },
            None,
        ]
    }

    assert isinstance(
        result["values"][0],
        Decimal,
    )

    assert type(result["values"][1]) is int

    assert isinstance(
        data["values"][0],
        float,
    )


@pytest.mark.parametrize(
    "value",
    [None, True, 100, "CPI", Decimal("100.5")],
)
def test_preserve_nonfloat_values(value: Any) -> None:
    result = normalise_extracted_numbers(value)

    assert result == value
    assert type(result) is type(value)


# Bronze metadata reconciliation


def test_valid_bronze_lineage(
    bronze_data: dict[str, Any],
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    validate_bronze_lineage(
        bronze_data,
        source,
        metadata,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("dataset_id", "incorrect"),
        ("year", 2024),
        ("year", "2025"),
        ("source_group", "fuel_prices"),
        ("source_file", "incorrect.zip"),
        ("source_url", "https://example.com/test.zip"),
        ("source_sha256", "b" * 64),
        ("source_file_size_bytes", -1),
        ("acquisition_method", "remote_download"),
    ],
)
def test_bronze_lineage_mismatch(
    bronze_data: dict[str, Any],
    source: DatasetSource,
    metadata: dict[str, Any],
    field: str,
    value: Any,
) -> None:
    bronze_data[field] = value

    with pytest.raises(
        ValueError,
        match=f"CPI Bronze lineage mismatch: {field}",
    ):
        validate_bronze_lineage(
            bronze_data,
            source,
            metadata,
        )


@pytest.mark.parametrize(
    "field",
    [
        "dataset_id",
        "year",
        "source_group",
        "source_file",
        "source_url",
        "source_sha256",
        "source_file_size_bytes",
        "acquisition_method",
    ],
)
def test_missing_bronze_lineage_field(
    bronze_data: dict[str, Any],
    source: DatasetSource,
    metadata: dict[str, Any],
    field: str,
) -> None:
    del bronze_data[field]

    with pytest.raises(
        ValueError,
        match=f"CPI Bronze lineage mismatch: {field}",
    ):
        validate_bronze_lineage(
            bronze_data,
            source,
            metadata,
        )


# Bronze extraction reconciliation


def test_original_extraction_matches(
    bronze_data: dict[str, Any],
    archive_path: Path,
) -> None:
    reconcile_bronze_extraction(
        bronze_data,
        archive_path,
    )


def test_modified_bronze_value_rejected(
    bronze_data: dict[str, Any],
    archive_path: Path,
) -> None:
    bronze_data["series"][0]["observations"][0] = Decimal("999")

    with pytest.raises(
        ValueError,
        match="CPI Bronze extraction mismatch: series",
    ):
        reconcile_bronze_extraction(
            bronze_data,
            archive_path,
        )


def test_modified_bronze_metadata_rejected(
    bronze_data: dict[str, Any],
    archive_path: Path,
) -> None:
    bronze_data["series"][0]["metadata"]["H04"] = "Incorrect category"

    with pytest.raises(
        ValueError,
        match="CPI Bronze extraction mismatch: series",
    ):
        reconcile_bronze_extraction(
            bronze_data,
            archive_path,
        )


@pytest.mark.parametrize(
    "field",
    [
        "worksheet_name",
        "period_headers",
        "total_series",
        "series",
    ],
)
def test_missing_extraction_field(
    bronze_data: dict[str, Any],
    archive_path: Path,
    field: str,
) -> None:
    del bronze_data[field]

    with pytest.raises(
        ValueError,
        match=f"CPI Bronze extraction field missing: {field}",
    ):
        reconcile_bronze_extraction(
            bronze_data,
            archive_path,
        )


# Source row lookup


def test_build_source_row_lookup(
    bronze_data: dict[str, Any],
) -> None:
    lookup = build_source_row_lookup(bronze_data)

    assert set(lookup) == {2, 3, 4}
    assert lookup[2]["metadata"]["H04"] == "CPI Headline"
    assert lookup[3]["metadata"]["H04"] == "All Items"
    assert lookup[4]["metadata"]["H04"] == "Fuel"


@pytest.mark.parametrize(
    "value",
    [None, {}, "invalid", 100],
)
def test_invalid_source_rows(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="series must be a list",
    ):
        build_source_row_lookup({"series": value})


def test_invalid_source_row_object() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI Bronze source row",
    ):
        build_source_row_lookup({"series": ["invalid"]})


@pytest.mark.parametrize(
    "value",
    [None, True, 1, 0, -1, 2.5, "2"],
)
def test_invalid_source_row_number(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI source row number",
    ):
        build_source_row_lookup(
            {
                "series": [
                    {"source_row": value},
                ]
            }
        )


def test_duplicate_source_row() -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate CPI source row: 2",
    ):
        build_source_row_lookup(
            {
                "series": [
                    {"source_row": 2},
                    {"source_row": 2},
                ]
            }
        )


# Monthly column lookup


def test_build_period_lookup(
    bronze_data: dict[str, Any],
) -> None:
    assert build_period_lookup(bronze_data) == {
        "MO112024": 0,
        "MO122024": 1,
        "MO012025": 2,
    }


@pytest.mark.parametrize(
    "value",
    [None, [], {}, "invalid", 100],
)
def test_invalid_period_headers(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="must be a non-empty list",
    ):
        build_period_lookup({"period_headers": value})


@pytest.mark.parametrize(
    "value",
    [None, 100, True, {}],
)
def test_invalid_period_header(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI Bronze period header",
    ):
        build_period_lookup({"period_headers": [value]})


def test_duplicate_period_header() -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate CPI period header",
    ):
        build_period_lookup(
            {
                "period_headers": [
                    "MO112024",
                    "MO112024",
                ]
            }
        )


# Registered source row resolution


def test_resolve_expected_source_rows(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    assert build_expected_source_rows(
        bronze_data,
        registry,
    ) == {
        "headline_cpi": 2,
        "fuel": 4,
    }


def test_duplicate_source_id_resolved_by_category(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    expected = build_expected_source_rows(
        bronze_data,
        registry,
    )

    assert expected["headline_cpi"] == 2
    assert expected["headline_cpi"] != 3


# Individual Silver observation reconciliation


def test_valid_observation(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    assert (
        reconcile_record(
            target,
            bronze_data,
            registry,
        )
        == []
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_dataset_id", "incorrect"),
        ("source_file", "incorrect.zip"),
        ("source_url", "https://example.com/test.zip"),
        ("source_sha256", "b" * 64),
        ("source_workbook", "Incorrect.xlsx"),
        ("source_worksheet", "Incorrect worksheet"),
    ],
)
def test_source_lineage_mismatch(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    field: str,
    value: str,
) -> None:
    changes: dict[str, Any] = {field: value}

    record = replace(target, **changes)

    issues = reconcile_record(
        record,
        bronze_data,
        registry,
    )

    assert any(
        issue.rule == "source_lineage_mismatch" and field in issue.message
        for issue in issues
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_series_id", "UNKNOWN"),
        ("source_category", "Incorrect category"),
        ("source_description", "Incorrect description"),
        ("source_detail", "Incorrect detail"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2025 = 100"),
        ("source_start_period", "2000 01"),
        ("frequency", "annual"),
    ],
)
def test_source_metadata_mismatch(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    field: str,
    value: str,
) -> None:
    changes: dict[str, Any] = {field: value}

    record = replace(target, **changes)

    issues = reconcile_record(
        record,
        bronze_data,
        registry,
    )

    assert any(
        issue.rule == "source_metadata_mismatch" and field in issue.message
        for issue in issues
    )


@pytest.mark.parametrize(
    ("changes", "expected_rule"),
    [
        (
            {"series_id": "unknown"},
            "unknown_source_series",
        ),
        (
            {"source_row": 3},
            "incorrect_source_row",
        ),
        (
            {"source_row": 999},
            "source_row_not_found",
        ),
        (
            {"source_period_header": "MO122024"},
            "incorrect_source_period",
        ),
        (
            {"source_period_header": "MO012000"},
            "source_period_not_found",
        ),
        (
            {"raw_index_value": "999"},
            "raw_source_value_mismatch",
        ),
        (
            {"index_value": Decimal("999")},
            "normalised_source_value_mismatch",
        ),
        (
            {"is_missing": True},
            "source_missing_flag_mismatch",
        ),
    ],
)
def test_corrupted_observation(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    changes: dict[str, Any],
    expected_rule: str,
) -> None:
    record = replace(target, **changes)

    issues = reconcile_record(
        record,
        bronze_data,
        registry,
    )

    assert expected_rule in {issue.rule for issue in issues}


def test_missing_source_observation(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    bronze_data["series"][0]["observations"] = []

    issues = reconcile_record(
        target,
        bronze_data,
        registry,
    )

    assert any(issue.rule == "source_observation_not_found" for issue in issues)


def test_missing_index_reconciles(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    bronze_data["series"][0]["observations"][0] = None

    record = replace(
        target,
        raw_index_value=None,
        index_value=None,
        is_missing=True,
    )

    assert (
        reconcile_record(
            record,
            bronze_data,
            registry,
        )
        == []
    )


def test_reconciliation_preserves_input(
    target: CpiObservation,
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    original_data = deepcopy(bronze_data)

    reconcile_record(
        target,
        bronze_data,
        registry,
    )

    assert bronze_data == original_data


# End-to-end source reconciliation


def test_complete_reconciliation(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    report = reconcile_cpi_lineage(
        observations,
        bronze_path,
        archive_path,
        source,
        registry,
    )

    assert report.dataset_id == source.id
    assert report.source_sha256 == calculate_checksum(archive_path)
    assert report.archive_verified is True
    assert report.bronze_verified is True
    assert report.total_records == 6
    assert report.reconciled_records == 6
    assert report.reconciliation_percentage == 100.0
    assert report.error_count == 0
    assert report.passed is True
    assert report.issues == ()

    enforce_cpi_lineage(report)


def test_empty_dataset_rejected(
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    report = reconcile_cpi_lineage(
        [],
        bronze_path,
        archive_path,
        source,
        registry,
    )

    assert report.passed is False
    assert report.total_records == 0
    assert report.reconciled_records == 0
    assert report.error_count == 1
    assert report.issues[0].rule == "empty_dataset"


def test_duplicate_primary_key_rejected(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    records = observations + [observations[0]]

    report = reconcile_cpi_lineage(
        records,
        bronze_path,
        archive_path,
        source,
        registry,
    )

    assert report.passed is False
    assert report.total_records == 7
    assert report.reconciled_records == 5
    assert report.error_count == 2

    assert all(issue.rule == "duplicate_primary_key" for issue in report.issues)


def test_corrupted_silver_dataset(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    records = observations.copy()

    records[0] = replace(
        records[0],
        index_value=Decimal("999"),
    )

    report = reconcile_cpi_lineage(
        records,
        bronze_path,
        archive_path,
        source,
        registry,
    )

    assert report.passed is False
    assert report.total_records == 6
    assert report.reconciled_records == 5
    assert report.error_count == 1

    assert report.issues[0].rule == ("normalised_source_value_mismatch")

    with pytest.raises(
        ValueError,
        match="CPI source lineage reconciliation failed",
    ):
        enforce_cpi_lineage(report)


def test_modified_bronze_file_rejected(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    data = json.loads(bronze_path.read_text(encoding="utf-8"))

    data["series"][0]["observations"][0] = 999

    bronze_path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="CPI Bronze extraction mismatch: series",
    ):
        reconcile_cpi_lineage(
            observations,
            bronze_path,
            archive_path,
            source,
            registry,
        )


def test_modified_archive_rejected(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    # Add a valid ZIP member after metadata creation.
    with ZipFile(archive_path, "a") as archive:
        archive.writestr(
            "unexpected.txt",
            "Modified archive.",
        )

    with pytest.raises(ValueError):
        reconcile_cpi_lineage(
            observations,
            bronze_path,
            archive_path,
            source,
            registry,
        )


def test_missing_archive_rejected(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    archive_path.unlink()

    with pytest.raises(FileNotFoundError):
        reconcile_cpi_lineage(
            observations,
            bronze_path,
            archive_path,
            source,
            registry,
        )


def test_reconciliation_preserves_source_files(
    observations: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> None:
    archive_before = calculate_checksum(archive_path)
    bronze_before = calculate_checksum(bronze_path)

    reconcile_cpi_lineage(
        observations,
        bronze_path,
        archive_path,
        source,
        registry,
    )

    assert calculate_checksum(archive_path) == archive_before
    assert calculate_checksum(bronze_path) == bronze_before


# Reconciliation enforcement


def test_enforce_failed_report() -> None:
    report = CpiLineageReport(
        dataset_id="test",
        source_sha256="a" * 64,
        archive_verified=True,
        bronze_verified=True,
        total_records=3,
        reconciled_records=1,
        issues=(
            CpiLineageIssue(
                rule="incorrect_source_row",
                message="Incorrect row.",
                observation_date=date(2024, 1, 1),
                series_id="headline_cpi",
            ),
            CpiLineageIssue(
                rule="incorrect_source_row",
                message="Incorrect row.",
            ),
            CpiLineageIssue(
                rule="source_metadata_mismatch",
                message="Incorrect metadata.",
            ),
        ),
    )

    with pytest.raises(ValueError) as exc_info:
        enforce_cpi_lineage(report)

    message = str(exc_info.value)

    assert "3 errors" in message
    assert "1/3 records reconciled" in message
    assert "incorrect_source_row: 2" in message
    assert "source_metadata_mismatch: 1" in message
