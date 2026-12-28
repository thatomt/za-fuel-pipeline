import json
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from za_fuel_pipeline.extract.cpi_excel import extract_cpi_excel
from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import CpiSeriesRegistry
from za_fuel_pipeline.transform.cpi_transform import (
    normalise_index_value,
    select_source_series,
)
from za_fuel_pipeline.validation.cpi_source import validate_cpi_source


@dataclass(frozen=True)
class CpiLineageIssue:
    """Represent a source reconciliation failure."""

    rule: str
    message: str
    observation_date: date | None = None
    series_id: str | None = None


@dataclass(frozen=True)
class CpiLineageReport:
    """Summarise CPI source reconciliation results."""

    dataset_id: str
    source_sha256: str
    archive_verified: bool
    bronze_verified: bool
    total_records: int
    reconciled_records: int
    issues: tuple[CpiLineageIssue, ...]

    @property
    def error_count(self) -> int:
        """Return the number of reconciliation failures."""

        return len(self.issues)

    @property
    def passed(self) -> bool:
        """Determine whether source reconciliation passed."""

        return (
            self.archive_verified
            and self.bronze_verified
            and self.total_records > 0
            and self.reconciled_records == self.total_records
            and not self.issues
        )

    @property
    def reconciliation_percentage(self) -> float:
        """Return the percentage of reconciled observations."""

        if self.total_records == 0:
            return 0.0

        return self.reconciled_records / self.total_records * 100


def load_bronze_cpi(
    bronze_path: Path,
) -> dict[str, Any]:
    """Load extracted CPI Bronze data."""

    with bronze_path.open(encoding="utf-8") as file:
        data = json.load(
            file,
            parse_float=Decimal,
        )

    if not isinstance(data, dict):
        raise ValueError("CPI Bronze dataset must be a JSON object.")

    return data


def normalise_extracted_numbers(
    value: Any,
) -> Any:
    """Convert extracted floats to Decimal recursively."""

    if isinstance(value, float):
        return Decimal(str(value))

    if isinstance(value, list):
        return [normalise_extracted_numbers(item) for item in value]

    if isinstance(value, dict):
        return {key: normalise_extracted_numbers(item) for key, item in value.items()}

    return value


def validate_bronze_lineage(
    data: dict[str, Any],
    source: DatasetSource,
    metadata: dict[str, Any],
) -> None:
    """Verify Bronze metadata against the registered archive."""

    expected_fields = {
        "dataset_id": source.id,
        "year": source.year,
        "source_group": "inflation",
        "source_file": source.filename,
        "source_url": source.url,
        "source_sha256": metadata["sha256"],
        "source_file_size_bytes": metadata["file_size_bytes"],
        "acquisition_method": metadata["acquisition_method"],
    }

    for field, expected in expected_fields.items():
        actual = data.get(field)

        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(
                f"CPI Bronze lineage mismatch: {field}; "
                f"expected {expected!r}, "
                f"received {actual!r}."
            )


def reconcile_bronze_extraction(
    data: dict[str, Any],
    archive_path: Path,
) -> None:
    """Compare Bronze data against a fresh archive extraction."""

    extracted = normalise_extracted_numbers(extract_cpi_excel(archive_path))

    for field, expected in extracted.items():
        if field not in data:
            raise ValueError(f"CPI Bronze extraction field missing: {field}.")

        if data[field] != expected:
            raise ValueError(f"CPI Bronze extraction mismatch: {field}.")


def create_lineage_issue(
    record: CpiObservation,
    rule: str,
    message: str,
) -> CpiLineageIssue:
    """Create a finding associated with a Silver observation."""

    return CpiLineageIssue(
        rule=rule,
        message=message,
        observation_date=record.observation_date,
        series_id=record.series_id,
    )


def build_source_row_lookup(
    data: dict[str, Any],
) -> dict[int, dict[str, Any]]:
    """Index Bronze source rows by original worksheet row."""

    rows = data.get("series")

    if not isinstance(rows, list):
        raise ValueError("CPI Bronze series must be a list.")

    lookup: dict[int, dict[str, Any]] = {}

    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid CPI Bronze source row.")

        row_number = row.get("source_row")

        if type(row_number) is not int or row_number < 2:
            raise ValueError(f"Invalid CPI source row number: {row_number!r}.")

        if row_number in lookup:
            raise ValueError(f"Duplicate CPI source row: {row_number}.")

        lookup[row_number] = row

    return lookup


def build_period_lookup(
    data: dict[str, Any],
) -> dict[str, int]:
    """Map original monthly headers to observation positions."""

    headers = data.get("period_headers")

    if not isinstance(headers, list) or not headers:
        raise ValueError("CPI Bronze period headers must be a non-empty list.")

    lookup: dict[str, int] = {}

    for position, header in enumerate(headers):
        if not isinstance(header, str):
            raise ValueError("Invalid CPI Bronze period header.")

        if header in lookup:
            raise ValueError(f"Duplicate CPI period header: {header}.")

        lookup[header] = position

    return lookup


def build_expected_source_rows(
    data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> dict[str, int]:
    """Resolve the registered source row for each CPI series."""

    rows = data["series"]

    return {
        definition.series_id: select_source_series(
            rows,
            definition,
            registry,
        )["source_row"]
        for definition in registry.series
    }


def reconcile_observation(
    record: CpiObservation,
    data: dict[str, Any],
    row_lookup: dict[int, dict[str, Any]],
    period_lookup: dict[str, int],
    expected_source_rows: dict[str, int],
) -> list[CpiLineageIssue]:
    """Reconcile one Silver observation with its Bronze source."""

    issues: list[CpiLineageIssue] = []

    expected_lineage = {
        "source_dataset_id": data["dataset_id"],
        "source_file": data["source_file"],
        "source_url": data["source_url"],
        "source_sha256": data["source_sha256"],
        "source_workbook": data["workbook_name"],
        "source_worksheet": data["worksheet_name"],
    }

    for field, expected in expected_lineage.items():
        actual = getattr(record, field)

        if actual != expected:
            issues.append(
                create_lineage_issue(
                    record,
                    "source_lineage_mismatch",
                    f"{field}: expected {expected!r}, received {actual!r}.",
                )
            )

    expected_row = expected_source_rows.get(record.series_id)

    if expected_row is None:
        issues.append(
            create_lineage_issue(
                record,
                "unknown_source_series",
                "No registered source row for CPI series.",
            )
        )

    elif record.source_row != expected_row:
        issues.append(
            create_lineage_issue(
                record,
                "incorrect_source_row",
                f"Expected source row {expected_row}, received {record.source_row}.",
            )
        )

    row = row_lookup.get(record.source_row)

    if row is None:
        issues.append(
            create_lineage_issue(
                record,
                "source_row_not_found",
                f"Source row {record.source_row} does not exist.",
            )
        )

        return issues

    metadata = row["metadata"]

    expected_metadata = {
        "source_series_id": metadata["H03"],
        "source_category": metadata["H04"],
        "source_description": metadata["H05"],
        "source_detail": metadata["H06"],
        "geography": metadata["H13"],
        "measurement_type": metadata["H17"],
        "index_base_period": metadata["H18"],
        "source_start_period": metadata["H24"],
        "frequency": metadata["H25"],
    }

    for field, expected in expected_metadata.items():
        actual = getattr(record, field)

        if actual != expected:
            issues.append(
                create_lineage_issue(
                    record,
                    "source_metadata_mismatch",
                    f"{field}: expected {expected!r}, received {actual!r}.",
                )
            )

    expected_header = (
        f"MO{record.observation_date.month:02d}{record.observation_date.year:04d}"
    )

    if record.source_period_header != expected_header:
        issues.append(
            create_lineage_issue(
                record,
                "incorrect_source_period",
                f"Expected source period {expected_header}.",
            )
        )

    position = period_lookup.get(record.source_period_header)

    if position is None:
        issues.append(
            create_lineage_issue(
                record,
                "source_period_not_found",
                "Source monthly column does not exist.",
            )
        )

        return issues

    observations = row["observations"]

    if position >= len(observations):
        issues.append(
            create_lineage_issue(
                record,
                "source_observation_not_found",
                "Source observation position does not exist.",
            )
        )

        return issues

    raw_value = observations[position]

    expected_index = normalise_index_value(raw_value)

    expected_raw = None if expected_index is None else str(raw_value)

    if record.raw_index_value != expected_raw:
        issues.append(
            create_lineage_issue(
                record,
                "raw_source_value_mismatch",
                f"Expected raw value {expected_raw!r}, "
                f"received {record.raw_index_value!r}.",
            )
        )

    if record.index_value != expected_index:
        issues.append(
            create_lineage_issue(
                record,
                "normalised_source_value_mismatch",
                f"Expected index {expected_index}, received {record.index_value}.",
            )
        )

    if record.is_missing != (expected_index is None):
        issues.append(
            create_lineage_issue(
                record,
                "source_missing_flag_mismatch",
                "Missing-value flag differs from source observation.",
            )
        )

    return issues


def reconcile_cpi_lineage(
    records: list[CpiObservation],
    bronze_path: Path,
    archive_path: Path,
    source: DatasetSource,
    registry: CpiSeriesRegistry,
) -> CpiLineageReport:
    """Reconcile CPI Silver records with their original archive."""

    metadata = validate_cpi_source(
        archive_path,
        source,
    )

    data = load_bronze_cpi(bronze_path)

    validate_bronze_lineage(
        data,
        source,
        metadata,
    )

    reconcile_bronze_extraction(
        data,
        archive_path,
    )

    row_lookup = build_source_row_lookup(data)

    period_lookup = build_period_lookup(data)

    expected_source_rows = build_expected_source_rows(
        data,
        registry,
    )

    issues: list[CpiLineageIssue] = []

    reconciled_records = 0

    if not records:
        issues.append(
            CpiLineageIssue(
                rule="empty_dataset",
                message="No CPI observations to reconcile.",
            )
        )

    key_counts = Counter(record.primary_key for record in records)

    for record in records:
        record_issues = reconcile_observation(
            record,
            data,
            row_lookup,
            period_lookup,
            expected_source_rows,
        )

        if key_counts[record.primary_key] > 1:
            record_issues.append(
                create_lineage_issue(
                    record,
                    "duplicate_primary_key",
                    "Duplicate CPI observation primary key.",
                )
            )

        if not record_issues:
            reconciled_records += 1

        issues.extend(record_issues)

    return CpiLineageReport(
        dataset_id=source.id,
        source_sha256=metadata["sha256"],
        archive_verified=True,
        bronze_verified=True,
        total_records=len(records),
        reconciled_records=reconciled_records,
        issues=tuple(issues),
    )


def enforce_cpi_lineage(
    report: CpiLineageReport,
) -> None:
    """Reject observations that fail source reconciliation."""

    if report.passed:
        return

    findings = Counter(issue.rule for issue in report.issues)

    summary = "; ".join(f"{rule}: {count}" for rule, count in sorted(findings.items()))

    raise ValueError(
        "CPI source lineage reconciliation failed: "
        f"{report.error_count} errors; "
        f"{report.reconciled_records}/"
        f"{report.total_records} records reconciled. "
        f"{summary}"
    )
