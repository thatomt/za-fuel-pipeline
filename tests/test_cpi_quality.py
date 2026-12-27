from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
)
from za_fuel_pipeline.transform.inflation import calculate_inflation
from za_fuel_pipeline.validation.cpi_quality import (
    CpiQualityIssue,
    CpiQualityReport,
    calculate_expected_rate,
    create_issue,
    is_valid_index,
    validate_cpi_observations,
    validate_index_fields,
    validate_inflation_accuracy,
    validate_inflation_fields,
    validate_series_metadata,
    validate_source_lineage,
    validate_temporal_fields,
)


@pytest.fixture
def registry() -> CpiSeriesRegistry:
    """Create an isolated CPI series registry."""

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
        ),
    )


def create_observation(
    year: int = 2024,
    month: int = 1,
    index: str | None = "100",
) -> CpiObservation:
    """Create a synthetic CPI observation."""

    return CpiObservation(
        observation_date=date(year, month, 1),
        year=year,
        month=month,
        series_id="headline_cpi",
        series_name="Headline CPI",
        series_group="headline",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        source_description="",
        source_detail=None,
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        source_start_period="2008 01",
        raw_index_value=index,
        index_value=(Decimal(index) if index is not None else None),
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=index is None,
        source_dataset_id="cpi_history_test",
        source_file="cpi_history_test.zip",
        source_url="https://www.statssa.gov.za/test.zip",
        source_sha256="a" * 64,
        source_workbook="CPI history.xlsx",
        source_worksheet="Excel table from 2008",
        source_row=14,
        source_period_header=f"MO{month:02d}{year}",
    )


@pytest.fixture
def observations() -> list[CpiObservation]:
    """Create thirteen consecutive monthly observations."""

    records = [
        create_observation(
            year=2024,
            month=month,
            index=str(99 + month),
        )
        for month in range(1, 13)
    ]

    records.append(
        create_observation(
            year=2025,
            month=1,
            index="112",
        )
    )

    return calculate_inflation(records)


def get_rules(
    issues: list[CpiQualityIssue],
) -> set[str]:
    """Return the validation rules associated with findings."""

    return {issue.rule for issue in issues}


# Quality issue and report models


def test_create_error_issue() -> None:
    record = create_observation()

    issue = create_issue(
        record,
        "test_rule",
        "Test message.",
    )

    assert issue.rule == "test_rule"
    assert issue.severity == "error"
    assert issue.message == "Test message."
    assert issue.observation_date == record.observation_date
    assert issue.series_id == record.series_id


def test_create_warning_issue() -> None:
    issue = create_issue(
        create_observation(),
        "test_warning",
        "Test warning.",
        severity="warning",
    )

    assert issue.severity == "warning"


def test_quality_report_counts() -> None:
    report = CpiQualityReport(
        total_records=10,
        available_indices=8,
        missing_indices=2,
        available_mom_rates=7,
        available_yoy_rates=5,
        issues=(
            CpiQualityIssue(
                rule="test_error",
                severity="error",
                message="Error.",
            ),
            CpiQualityIssue(
                rule="test_warning",
                severity="warning",
                message="Warning.",
            ),
        ),
    )

    assert report.error_count == 1
    assert report.warning_count == 1
    assert report.passed is False
    assert report.index_completeness == 80.0
    assert report.mom_completeness == 70.0
    assert report.yoy_completeness == 50.0


def test_empty_report_completeness() -> None:
    report = CpiQualityReport(
        total_records=0,
        available_indices=0,
        missing_indices=0,
        available_mom_rates=0,
        available_yoy_rates=0,
        issues=(),
    )

    assert report.index_completeness == 0.0
    assert report.mom_completeness == 0.0
    assert report.yoy_completeness == 0.0


# Index validity


@pytest.mark.parametrize(
    "value",
    [
        Decimal("0.1"),
        Decimal("100"),
        Decimal("143.7"),
    ],
)
def test_valid_index(value: Decimal) -> None:
    assert is_valid_index(value) is True


@pytest.mark.parametrize(
    "value",
    [
        None,
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        100,
        100.0,
        "100",
        True,
    ],
)
def test_invalid_index(value: Any) -> None:
    assert is_valid_index(value) is False


# Temporal validation


def test_valid_temporal_fields() -> None:
    assert validate_temporal_fields(create_observation()) == []


@pytest.mark.parametrize(
    ("changes", "expected_rule"),
    [
        (
            {"observation_date": date(2024, 1, 15)},
            "invalid_observation_date",
        ),
        (
            {"year": 2025},
            "inconsistent_observation_period",
        ),
        (
            {"month": 2},
            "inconsistent_observation_period",
        ),
        (
            {"source_period_header": "MO022024"},
            "invalid_source_period",
        ),
        (
            {"source_period_header": ""},
            "invalid_source_period",
        ),
    ],
)
def test_invalid_temporal_fields(
    changes: dict[str, Any],
    expected_rule: str,
) -> None:
    record = replace(
        create_observation(),
        **changes,
    )

    assert expected_rule in get_rules(validate_temporal_fields(record))


# Registry metadata validation


def test_valid_series_metadata(
    registry: CpiSeriesRegistry,
) -> None:
    assert (
        validate_series_metadata(
            create_observation(),
            registry,
        )
        == []
    )


def test_unknown_series(
    registry: CpiSeriesRegistry,
) -> None:
    record = replace(
        create_observation(),
        series_id="unknown",
    )

    issues = validate_series_metadata(
        record,
        registry,
    )

    assert get_rules(issues) == {"unknown_series"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("series_name", "Incorrect name"),
        ("series_group", "incorrect"),
        ("source_series_id", "UNKNOWN"),
        ("source_category", "All Items"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2025 = 100"),
        ("frequency", "annual"),
    ],
)
def test_invalid_series_metadata(
    registry: CpiSeriesRegistry,
    field: str,
    value: str,
) -> None:
    changes: dict[str, Any] = {field: value}

    record = replace(
        create_observation(),
        **changes,
    )

    issues = validate_series_metadata(
        record,
        registry,
    )

    assert len(issues) == 1
    assert issues[0].rule == "invalid_series_metadata"
    assert field in issues[0].message


# Index field validation


def test_valid_index_fields() -> None:
    assert validate_index_fields(create_observation()) == []


def test_missing_index_is_warning() -> None:
    issues = validate_index_fields(create_observation(index=None))

    assert len(issues) == 1
    assert issues[0].rule == "missing_index"
    assert issues[0].severity == "warning"


@pytest.mark.parametrize(
    "changes",
    [
        {"is_missing": True},
        {
            "is_missing": True,
            "index_value": None,
        },
        {
            "is_missing": True,
            "raw_index_value": None,
        },
    ],
)
def test_inconsistent_missing_index(
    changes: dict[str, Any],
) -> None:
    record = replace(
        create_observation(),
        **changes,
    )

    assert "inconsistent_missing_index" in get_rules(validate_index_fields(record))


@pytest.mark.parametrize(
    "value",
    [
        None,
        Decimal("0"),
        Decimal("-100"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_normalised_index(
    value: Decimal | None,
) -> None:
    record = replace(
        create_observation(),
        index_value=value,
    )

    assert "invalid_index" in get_rules(validate_index_fields(record))


@pytest.mark.parametrize(
    "value",
    [None, "", "   "],
)
def test_missing_raw_index(
    value: str | None,
) -> None:
    record = replace(
        create_observation(),
        raw_index_value=value,
    )

    assert "missing_raw_index" in get_rules(validate_index_fields(record))


@pytest.mark.parametrize(
    "value",
    ["invalid", "100abc", "1.2.3"],
)
def test_invalid_raw_index(value: str) -> None:
    record = replace(
        create_observation(),
        raw_index_value=value,
    )

    assert "invalid_raw_index" in get_rules(validate_index_fields(record))


@pytest.mark.parametrize(
    "value",
    ["101", "0", "-100", "NaN", "Infinity"],
)
def test_raw_index_mismatch(value: str) -> None:
    record = replace(
        create_observation(),
        raw_index_value=value,
    )

    assert "raw_index_mismatch" in get_rules(validate_index_fields(record))


def test_equivalent_raw_index() -> None:
    record = replace(
        create_observation(),
        raw_index_value="100.000",
    )

    assert validate_index_fields(record) == []


# Source lineage validation


def test_valid_source_lineage() -> None:
    assert validate_source_lineage(create_observation()) == []


@pytest.mark.parametrize(
    "field",
    [
        "source_dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
        "source_workbook",
        "source_worksheet",
        "source_start_period",
        "source_period_header",
    ],
)
def test_missing_source_lineage(field: str) -> None:
    changes: dict[str, Any] = {field: ""}

    record = replace(
        create_observation(),
        **changes,
    )

    issues = validate_source_lineage(record)

    assert any(
        issue.rule == "missing_source_lineage" and field in issue.message
        for issue in issues
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/file.zip",
        "not-a-url",
        "https://",
        "ftp://example.com/file.zip",
        "https://[invalid",
    ],
)
def test_invalid_source_url(url: str) -> None:
    record = replace(
        create_observation(),
        source_url=url,
    )

    assert "invalid_source_url" in get_rules(validate_source_lineage(record))


@pytest.mark.parametrize(
    "checksum",
    [
        "a" * 63,
        "a" * 65,
        "z" * 64,
        "invalid",
        "",
    ],
)
def test_invalid_source_checksum(
    checksum: str,
) -> None:
    record = replace(
        create_observation(),
        source_sha256=checksum,
    )

    assert "invalid_source_checksum" in get_rules(validate_source_lineage(record))


def test_uppercase_checksum_allowed() -> None:
    record = replace(
        create_observation(),
        source_sha256="A" * 64,
    )

    assert validate_source_lineage(record) == []


@pytest.mark.parametrize(
    "row",
    [0, 1, -1, True, 2.5, "14", None],
)
def test_invalid_source_row(row: Any) -> None:
    record = replace(
        create_observation(),
        source_row=row,
    )

    assert "invalid_source_row" in get_rules(validate_source_lineage(record))


# Inflation field validation


@pytest.mark.parametrize(
    "value",
    [
        None,
        Decimal("0"),
        Decimal("5.0000"),
        Decimal("-5.0000"),
        Decimal("150"),
        Decimal("-100"),
    ],
)
def test_valid_inflation_fields(
    value: Decimal | None,
) -> None:
    record = replace(
        create_observation(),
        mom_inflation_pct=value,
        yoy_inflation_pct=value,
    )

    assert validate_inflation_fields(record) == []


@pytest.mark.parametrize(
    "field",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
@pytest.mark.parametrize(
    "value",
    [
        Decimal("-100.0001"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        5,
        5.0,
        "5",
    ],
)
def test_invalid_inflation_fields(
    field: str,
    value: Any,
) -> None:
    changes: dict[str, Any] = {field: value}

    record = replace(
        create_observation(),
        **changes,
    )

    assert "invalid_inflation_rate" in get_rules(validate_inflation_fields(record))


@pytest.mark.parametrize(
    "field",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
def test_inflation_without_index(
    field: str,
) -> None:
    changes: dict[str, Any] = {
        field: Decimal("5"),
    }

    record = replace(
        create_observation(index=None),
        **changes,
    )

    assert "inflation_without_index" in get_rules(validate_inflation_fields(record))


# Independent inflation recalculation


@pytest.mark.parametrize(
    ("current", "previous", "expected"),
    [
        ("105", "100", "5.0000"),
        ("95", "100", "-5.0000"),
        ("100", "100", "0.0000"),
        ("42.2", "41.9", "0.7160"),
        ("103.456", "100", "3.4560"),
    ],
)
def test_expected_inflation_rate(
    current: str,
    previous: str,
    expected: str,
) -> None:
    result = calculate_expected_rate(
        create_observation(month=2, index=current),
        create_observation(month=1, index=previous),
        decimal_places=4,
    )

    assert result == Decimal(expected)


def test_expected_rate_without_previous_period() -> None:
    assert (
        calculate_expected_rate(
            create_observation(),
            None,
            decimal_places=4,
        )
        is None
    )


@pytest.mark.parametrize(
    ("current", "previous"),
    [
        (None, "100"),
        ("100", None),
        (None, None),
        ("0", "100"),
        ("100", "0"),
        ("NaN", "100"),
        ("100", "Infinity"),
    ],
)
def test_expected_rate_with_invalid_indices(
    current: str | None,
    previous: str | None,
) -> None:
    assert (
        calculate_expected_rate(
            create_observation(month=2, index=current),
            create_observation(month=1, index=previous),
            decimal_places=4,
        )
        is None
    )


def test_expected_rate_with_inconsistent_missing_flag() -> None:
    current = replace(
        create_observation(month=2),
        index_value=None,
    )

    assert (
        calculate_expected_rate(
            current,
            create_observation(month=1),
            decimal_places=4,
        )
        is None
    )


def test_expected_rate_with_custom_precision() -> None:
    result = calculate_expected_rate(
        create_observation(month=2, index="103.456"),
        create_observation(month=1, index="100"),
        decimal_places=2,
    )

    assert result == Decimal("3.46")


# Inflation accuracy validation


def test_correct_inflation_rates(
    observations: list[CpiObservation],
) -> None:
    assert validate_inflation_accuracy(observations) == []


@pytest.mark.parametrize(
    "field",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
@pytest.mark.parametrize(
    "value",
    [Decimal("999"), None],
)
def test_incorrect_inflation_rate(
    observations: list[CpiObservation],
    field: str,
    value: Decimal | None,
) -> None:
    records = observations.copy()

    changes: dict[str, Any] = {field: value}

    records[-1] = replace(
        records[-1],
        **changes,
    )

    issues = validate_inflation_accuracy(records)

    assert len(issues) == 1
    assert issues[0].rule == "inflation_calculation_mismatch"
    assert field in issues[0].message


@pytest.mark.parametrize(
    "field",
    ["mom_inflation_pct", "yoy_inflation_pct"],
)
def test_unexpected_historical_rate(
    field: str,
) -> None:
    changes: dict[str, Any] = {
        field: Decimal("0"),
    }

    record = replace(
        create_observation(),
        **changes,
    )

    issues = validate_inflation_accuracy([record])

    assert len(issues) == 1
    assert issues[0].rule == "inflation_calculation_mismatch"


def test_accuracy_with_calendar_gap() -> None:
    records = calculate_inflation(
        [
            create_observation(month=1),
            create_observation(month=3, index="110"),
        ]
    )

    assert validate_inflation_accuracy(records) == []


def test_accuracy_with_missing_index() -> None:
    records = calculate_inflation(
        [
            create_observation(month=1),
            create_observation(month=2, index=None),
            create_observation(month=3, index="110"),
        ]
    )

    assert validate_inflation_accuracy(records) == []


def test_accuracy_with_unsorted_records(
    observations: list[CpiObservation],
) -> None:
    assert validate_inflation_accuracy(list(reversed(observations))) == []


def test_accuracy_with_custom_precision() -> None:
    records = calculate_inflation(
        [
            create_observation(month=1),
            create_observation(month=2, index="103.456"),
        ],
        decimal_places=2,
    )

    assert (
        validate_inflation_accuracy(
            records,
            decimal_places=2,
        )
        == []
    )


# Complete CPI quality validation


def test_valid_dataset(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    report = validate_cpi_observations(
        observations,
        registry,
    )

    assert report.passed is True
    assert report.total_records == 13
    assert report.available_indices == 13
    assert report.missing_indices == 0
    assert report.available_mom_rates == 12
    assert report.available_yoy_rates == 1
    assert report.index_completeness == 100.0
    assert report.error_count == 0
    assert report.warning_count == 0
    assert report.issues == ()


def test_empty_dataset(
    registry: CpiSeriesRegistry,
) -> None:
    report = validate_cpi_observations(
        [],
        registry,
    )

    assert report.passed is False
    assert report.error_count == 1
    assert report.issues[0].rule == "empty_dataset"
    assert report.total_records == 0


def test_single_observation(
    registry: CpiSeriesRegistry,
) -> None:
    report = validate_cpi_observations(
        [create_observation()],
        registry,
    )

    assert report.passed is True
    assert report.available_mom_rates == 0
    assert report.available_yoy_rates == 0


def test_duplicate_primary_key(
    registry: CpiSeriesRegistry,
) -> None:
    record = create_observation()

    report = validate_cpi_observations(
        [record, record],
        registry,
    )

    assert report.passed is False

    assert any(issue.rule == "duplicate_primary_key" for issue in report.issues)


def test_missing_index_warning_allows_validation(
    registry: CpiSeriesRegistry,
) -> None:
    report = validate_cpi_observations(
        [create_observation(index=None)],
        registry,
    )

    assert report.passed is True
    assert report.error_count == 0
    assert report.warning_count == 1
    assert report.missing_indices == 1
    assert report.available_indices == 0
    assert report.index_completeness == 0.0


@pytest.mark.parametrize(
    ("changes", "expected_rule"),
    [
        (
            {"index_value": Decimal("-100")},
            "invalid_index",
        ),
        (
            {"mom_inflation_pct": Decimal("999")},
            "inflation_calculation_mismatch",
        ),
        (
            {"geography": "Total country"},
            "invalid_series_metadata",
        ),
        (
            {"source_sha256": "invalid"},
            "invalid_source_checksum",
        ),
        (
            {"source_period_header": "MO012000"},
            "invalid_source_period",
        ),
        (
            {"raw_index_value": None},
            "missing_raw_index",
        ),
    ],
)
def test_corrupted_dataset_rejected(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    changes: dict[str, Any],
    expected_rule: str,
) -> None:
    records = observations.copy()

    records[-1] = replace(
        records[-1],
        **changes,
    )

    report = validate_cpi_observations(
        records,
        registry,
    )

    assert report.passed is False
    assert report.error_count > 0

    assert any(issue.rule == expected_rule for issue in report.issues)


def test_multiple_structural_errors(
    registry: CpiSeriesRegistry,
) -> None:
    record = replace(
        create_observation(),
        geography="Total country",
        source_sha256="invalid",
        source_row=0,
    )

    report = validate_cpi_observations(
        [record],
        registry,
    )

    assert report.passed is False
    assert report.error_count == 3


def test_accuracy_skipped_after_structural_error(
    registry: CpiSeriesRegistry,
) -> None:
    record = replace(
        create_observation(),
        observation_date=date(2024, 1, 15),
        mom_inflation_pct=Decimal("999"),
    )

    report = validate_cpi_observations(
        [record],
        registry,
    )

    rules = {issue.rule for issue in report.issues}

    assert report.passed is False
    assert "invalid_observation_date" in rules
    assert "inflation_calculation_mismatch" not in rules


def test_nonfinite_rate_rejected_without_crashing(
    registry: CpiSeriesRegistry,
) -> None:
    record = replace(
        create_observation(),
        mom_inflation_pct=Decimal("sNaN"),
    )

    report = validate_cpi_observations(
        [record],
        registry,
    )

    assert report.passed is False

    assert any(issue.rule == "invalid_inflation_rate" for issue in report.issues)


def test_validation_preserves_input(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    original = observations.copy()

    validate_cpi_observations(
        observations,
        registry,
    )

    assert observations == original


def test_validation_is_deterministic(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
) -> None:
    assert validate_cpi_observations(
        observations,
        registry,
    ) == validate_cpi_observations(
        observations,
        registry,
    )


def test_validation_with_custom_precision(
    registry: CpiSeriesRegistry,
) -> None:
    records = calculate_inflation(
        [
            create_observation(month=1),
            create_observation(month=2, index="103.456"),
        ],
        decimal_places=2,
    )

    report = validate_cpi_observations(
        records,
        registry,
        decimal_places=2,
    )

    assert report.passed is True


def test_invalid_validation_precision(
    registry: CpiSeriesRegistry,
) -> None:
    with pytest.raises(
        ValueError,
        match="Decimal places must be an integer",
    ):
        validate_cpi_observations(
            [],
            registry,
            decimal_places=-1,
        )
