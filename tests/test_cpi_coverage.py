import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
)
from za_fuel_pipeline.validation.cpi_coverage import (
    CpiCoverageConfig,
    CpiCoverageReport,
    build_expected_keys,
    enforce_cpi_coverage,
    generate_monthly_periods,
    load_cpi_coverage_config,
    parse_coverage_period,
    validate_cpi_coverage,
)


@pytest.fixture
def registry() -> CpiSeriesRegistry:
    """Create a registry containing two CPI series."""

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
def config() -> CpiCoverageConfig:
    """Create a three-month coverage configuration."""

    return CpiCoverageConfig(
        first_period=date(2024, 11, 1),
        last_period=date(2025, 1, 1),
        allow_missing_indices=False,
    )


@pytest.fixture
def config_data() -> dict[str, Any]:
    """Create valid JSON configuration data."""

    return {
        "schema_version": "1.0",
        "dataset": "inflation",
        "first_period": "2024-11-01",
        "last_period": "2025-01-01",
        "allow_missing_indices": False,
    }


def write_config(
    tmp_path: Path,
    data: Any,
) -> Path:
    """Write an isolated coverage configuration."""

    path = tmp_path / "cpi_coverage.json"

    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    return path


def create_observation(
    period: date,
    definition: CpiSeries,
    index: str | None = "100",
) -> CpiObservation:
    """Create a synthetic CPI observation."""

    return CpiObservation(
        observation_date=period,
        year=period.year,
        month=period.month,
        series_id=definition.series_id,
        series_name=definition.name,
        series_group=definition.group,
        source_series_id=definition.source_series_id,
        source_category=definition.source_category,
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
        source_row=(14 if definition.series_id == "headline_cpi" else 87),
        source_period_header=(f"MO{period.month:02d}{period.year:04d}"),
    )


@pytest.fixture
def observations(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> list[CpiObservation]:
    """Create a complete six-record CPI dataset."""

    periods = generate_monthly_periods(
        config.first_period,
        config.last_period,
    )

    return [
        create_observation(period, definition)
        for period in periods
        for definition in registry.series
    ]


# Coverage period parsing


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2008-01-01", date(2008, 1, 1)),
        ("2024-02-01", date(2024, 2, 1)),
        ("2026-11-01", date(2026, 11, 1)),
    ],
)
def test_parse_valid_period(
    value: str,
    expected: date,
) -> None:
    assert (
        parse_coverage_period(
            value,
            "first_period",
        )
        == expected
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        20240101,
        True,
        [],
        {},
        "",
        "invalid",
        "2024-13-01",
        "2024-02-30",
        "2024-1-01",
    ],
)
def test_parse_invalid_period(
    value: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI coverage period",
    ):
        parse_coverage_period(
            value,
            "first_period",
        )


@pytest.mark.parametrize(
    "value",
    [
        "2024-01-15",
        "2024-02-29",
        "20240101",
    ],
)
def test_period_requires_canonical_month_start(
    value: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="YYYY-MM-01",
    ):
        parse_coverage_period(
            value,
            "first_period",
        )


# Configuration loading


def test_load_valid_config(
    tmp_path: Path,
    config_data: dict[str, Any],
    config: CpiCoverageConfig,
) -> None:
    path = write_config(tmp_path, config_data)

    assert load_cpi_coverage_config(path) == config


def test_load_config_allowing_missing_indices(
    tmp_path: Path,
    config_data: dict[str, Any],
) -> None:
    config_data["allow_missing_indices"] = True

    path = write_config(tmp_path, config_data)

    result = load_cpi_coverage_config(path)

    assert result.allow_missing_indices is True


def test_missing_config_file(
    tmp_path: Path,
) -> None:
    with pytest.raises(FileNotFoundError):
        load_cpi_coverage_config(tmp_path / "missing.json")


def test_invalid_json(
    tmp_path: Path,
) -> None:
    path = tmp_path / "invalid.json"

    path.write_text(
        "{invalid",
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        load_cpi_coverage_config(path)


@pytest.mark.parametrize(
    "data",
    [None, [], "invalid", 100],
)
def test_config_must_be_object(
    tmp_path: Path,
    data: Any,
) -> None:
    path = write_config(tmp_path, data)

    with pytest.raises(
        ValueError,
        match="must be a JSON object",
    ):
        load_cpi_coverage_config(path)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "schema_version",
            "2.0",
            "Unsupported CPI coverage schema",
        ),
        (
            "dataset",
            "fuel_prices",
            "Invalid CPI coverage dataset",
        ),
        (
            "first_period",
            "2025-02-01",
            "First CPI period cannot follow",
        ),
        (
            "last_period",
            "2024-10-01",
            "First CPI period cannot follow",
        ),
        (
            "first_period",
            "invalid",
            "Invalid CPI coverage period",
        ),
        (
            "last_period",
            "invalid",
            "Invalid CPI coverage period",
        ),
    ],
)
def test_invalid_config_fields(
    tmp_path: Path,
    config_data: dict[str, Any],
    field: str,
    value: Any,
    message: str,
) -> None:
    config_data[field] = value

    path = write_config(tmp_path, config_data)

    with pytest.raises(ValueError, match=message):
        load_cpi_coverage_config(path)


@pytest.mark.parametrize(
    "value",
    [None, 0, 1, "true", "false", [], {}],
)
def test_invalid_missing_index_policy(
    tmp_path: Path,
    config_data: dict[str, Any],
    value: Any,
) -> None:
    config_data["allow_missing_indices"] = value

    path = write_config(tmp_path, config_data)

    with pytest.raises(
        ValueError,
        match="allow_missing_indices must be a boolean",
    ):
        load_cpi_coverage_config(path)


@pytest.mark.parametrize(
    "field",
    [
        "schema_version",
        "dataset",
        "first_period",
        "last_period",
        "allow_missing_indices",
    ],
)
def test_missing_config_field(
    tmp_path: Path,
    config_data: dict[str, Any],
    field: str,
) -> None:
    del config_data[field]

    path = write_config(tmp_path, config_data)

    with pytest.raises(ValueError):
        load_cpi_coverage_config(path)


# Monthly calendar generation


def test_generate_monthly_periods() -> None:
    assert generate_monthly_periods(
        date(2024, 11, 1),
        date(2025, 2, 1),
    ) == (
        date(2024, 11, 1),
        date(2024, 12, 1),
        date(2025, 1, 1),
        date(2025, 2, 1),
    )


def test_single_month_coverage() -> None:
    period = date(2024, 1, 1)

    assert generate_monthly_periods(
        period,
        period,
    ) == (period,)


def test_complete_year() -> None:
    periods = generate_monthly_periods(
        date(2024, 1, 1),
        date(2024, 12, 1),
    )

    assert len(periods) == 12
    assert periods[0] == date(2024, 1, 1)
    assert periods[-1] == date(2024, 12, 1)


def test_leap_year_periods() -> None:
    assert generate_monthly_periods(
        date(2024, 1, 1),
        date(2024, 3, 1),
    ) == (
        date(2024, 1, 1),
        date(2024, 2, 1),
        date(2024, 3, 1),
    )


def test_historical_calendar() -> None:
    periods = generate_monthly_periods(
        date(2008, 1, 1),
        date(2026, 11, 1),
    )

    assert len(periods) == 227
    assert len(set(periods)) == 227
    assert periods == tuple(sorted(periods))


def test_maximum_supported_year() -> None:
    assert generate_monthly_periods(
        date(9999, 11, 1),
        date(9999, 12, 1),
    ) == (
        date(9999, 11, 1),
        date(9999, 12, 1),
    )


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (
            date(2024, 1, 15),
            date(2024, 3, 1),
        ),
        (
            date(2024, 1, 1),
            date(2024, 3, 15),
        ),
    ],
)
def test_invalid_calendar_boundaries(
    first: date,
    last: date,
) -> None:
    with pytest.raises(
        ValueError,
        match="first day of a month",
    ):
        generate_monthly_periods(first, last)


def test_reversed_calendar_boundaries() -> None:
    with pytest.raises(
        ValueError,
        match="First CPI period cannot follow",
    ):
        generate_monthly_periods(
            date(2025, 1, 1),
            date(2024, 1, 1),
        )


# Expected primary keys


def test_build_expected_keys(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    keys = build_expected_keys(
        registry,
        config,
    )

    assert keys == {
        (date(2024, 11, 1), "headline_cpi"),
        (date(2024, 11, 1), "fuel"),
        (date(2024, 12, 1), "headline_cpi"),
        (date(2024, 12, 1), "fuel"),
        (date(2025, 1, 1), "headline_cpi"),
        (date(2025, 1, 1), "fuel"),
    }


def test_empty_registry_rejected(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    empty_registry = replace(
        registry,
        series=(),
    )

    with pytest.raises(
        ValueError,
        match="registry contains no series",
    ):
        build_expected_keys(
            empty_registry,
            config,
        )


def test_duplicate_registry_ids_rejected(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    duplicate_registry = replace(
        registry,
        series=(
            registry.series[0],
            registry.series[0],
        ),
    )

    with pytest.raises(
        ValueError,
        match="Duplicate CPI series IDs",
    ):
        build_expected_keys(
            duplicate_registry,
            config,
        )


# Coverage report properties


def test_empty_report_percentage() -> None:
    report = CpiCoverageReport(
        expected_series=0,
        expected_periods=0,
        expected_records=0,
        actual_records=0,
        unique_records=0,
        missing_keys=(),
        unexpected_keys=(),
        duplicate_keys=(),
        missing_index_keys=(),
        allow_missing_indices=False,
    )

    assert report.coverage_percentage == 0.0


def test_complete_dataset(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    assert report.passed is True
    assert report.expected_series == 2
    assert report.expected_periods == 3
    assert report.expected_records == 6
    assert report.actual_records == 6
    assert report.unique_records == 6
    assert report.missing_keys == ()
    assert report.unexpected_keys == ()
    assert report.duplicate_keys == ()
    assert report.missing_index_keys == ()
    assert report.coverage_percentage == 100.0


def test_empty_dataset(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        [],
        registry,
        config,
    )

    assert report.passed is False
    assert report.actual_records == 0
    assert report.unique_records == 0
    assert len(report.missing_keys) == 6
    assert report.coverage_percentage == 0.0


def test_missing_observation(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        observations[1:],
        registry,
        config,
    )

    assert report.passed is False
    assert report.missing_keys == (observations[0].primary_key,)
    assert report.coverage_percentage == pytest.approx(5 / 6 * 100)


def test_missing_entire_series(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = [record for record in observations if record.series_id != "headline_cpi"]

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.passed is False
    assert len(report.missing_keys) == 3
    assert report.coverage_percentage == 50.0

    assert all(key[1] == "headline_cpi" for key in report.missing_keys)


def test_missing_entire_month(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = [
        record
        for record in observations
        if record.observation_date != date(2024, 12, 1)
    ]

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.passed is False
    assert len(report.missing_keys) == 2


def test_duplicate_observation(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = observations + [observations[0]]

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.passed is False
    assert report.actual_records == 7
    assert report.unique_records == 6
    assert report.coverage_percentage == 100.0

    assert report.duplicate_keys == (observations[0].primary_key,)


def test_multiple_duplicates_of_same_key(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = observations + [observations[0]] * 3

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.actual_records == 9
    assert len(report.duplicate_keys) == 1
    assert report.passed is False


def test_correct_count_but_incorrect_keys(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = observations[1:] + [observations[1]]

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.actual_records == 6
    assert report.expected_records == 6
    assert report.unique_records == 5
    assert len(report.missing_keys) == 1
    assert len(report.duplicate_keys) == 1
    assert report.passed is False


def test_unexpected_series(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    unexpected = replace(
        observations[0],
        series_id="unknown",
    )

    report = validate_cpi_coverage(
        observations + [unexpected],
        registry,
        config,
    )

    assert report.passed is False
    assert report.unexpected_keys == (unexpected.primary_key,)
    assert report.coverage_percentage == 100.0


@pytest.mark.parametrize(
    "period",
    [
        date(2024, 10, 1),
        date(2025, 2, 1),
    ],
)
def test_unexpected_historical_period(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
    period: date,
) -> None:
    unexpected = create_observation(
        period,
        registry.series[0],
    )

    report = validate_cpi_coverage(
        observations + [unexpected],
        registry,
        config,
    )

    assert report.passed is False
    assert report.unexpected_keys == (unexpected.primary_key,)


# Missing-index policy


def test_missing_index_rejected(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = observations.copy()

    records[0] = replace(
        records[0],
        index_value=None,
        raw_index_value=None,
        is_missing=True,
    )

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.passed is False
    assert report.coverage_percentage == 100.0
    assert report.missing_index_keys == (records[0].primary_key,)


@pytest.mark.parametrize(
    "changes",
    [
        {"is_missing": True},
        {"index_value": None},
    ],
)
def test_missing_index_detection(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
    changes: dict[str, Any],
) -> None:
    records = observations.copy()

    records[0] = replace(
        records[0],
        **changes,
    )

    report = validate_cpi_coverage(
        records,
        registry,
        config,
    )

    assert report.passed is False
    assert len(report.missing_index_keys) == 1


def test_missing_indices_allowed_by_config(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    records = observations.copy()

    records[0] = replace(
        records[0],
        raw_index_value=None,
        index_value=None,
        is_missing=True,
    )

    permissive_config = replace(
        config,
        allow_missing_indices=True,
    )

    report = validate_cpi_coverage(
        records,
        registry,
        permissive_config,
    )

    assert report.passed is True
    assert len(report.missing_index_keys) == 1

    enforce_cpi_coverage(report)


def test_missing_keys_rejected_even_with_permissive_policy(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    permissive_config = replace(
        config,
        allow_missing_indices=True,
    )

    report = validate_cpi_coverage(
        observations[1:],
        registry,
        permissive_config,
    )

    assert report.passed is False
    assert len(report.missing_keys) == 1


# Coverage enforcement


def test_enforce_valid_coverage(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    assert enforce_cpi_coverage(report) is None


@pytest.mark.parametrize(
    ("field", "message"),
    [
        (
            "missing_keys",
            "Missing observation keys: 1",
        ),
        (
            "unexpected_keys",
            "Unexpected observation keys: 1",
        ),
        (
            "duplicate_keys",
            "Duplicate observation keys: 1",
        ),
        (
            "missing_index_keys",
            "Missing CPI indices: 1",
        ),
    ],
)
def test_enforce_individual_failure(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
    field: str,
    message: str,
) -> None:
    report = validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    changes: dict[str, Any] = {
        field: (observations[0].primary_key,),
    }

    failed_report = replace(
        report,
        **changes,
    )

    with pytest.raises(ValueError, match=message):
        enforce_cpi_coverage(failed_report)


def test_enforce_multiple_failures(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    key = observations[0].primary_key

    failed_report = replace(
        report,
        missing_keys=(key,),
        unexpected_keys=(key,),
        duplicate_keys=(key,),
        missing_index_keys=(key,),
    )

    with pytest.raises(ValueError) as exc_info:
        enforce_cpi_coverage(failed_report)

    message = str(exc_info.value)

    assert "Missing observation keys: 1" in message
    assert "Unexpected observation keys: 1" in message
    assert "Duplicate observation keys: 1" in message
    assert "Missing CPI indices: 1" in message


def test_enforcement_respects_missing_index_policy(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    failed_report = replace(
        report,
        missing_keys=(observations[0].primary_key,),
        missing_index_keys=(observations[1].primary_key,),
        allow_missing_indices=True,
    )

    with pytest.raises(ValueError) as exc_info:
        enforce_cpi_coverage(failed_report)

    message = str(exc_info.value)

    assert "Missing observation keys" in message
    assert "Missing CPI indices" not in message


# Determinism and input preservation


def test_coverage_is_deterministic(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    assert validate_cpi_coverage(
        observations,
        registry,
        config,
    ) == validate_cpi_coverage(
        observations,
        registry,
        config,
    )


def test_input_order_does_not_affect_coverage(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    assert validate_cpi_coverage(
        observations,
        registry,
        config,
    ) == validate_cpi_coverage(
        list(reversed(observations)),
        registry,
        config,
    )


def test_missing_keys_are_sorted(
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    report = validate_cpi_coverage(
        [],
        registry,
        config,
    )

    assert report.missing_keys == tuple(sorted(report.missing_keys))


def test_validation_preserves_input(
    observations: list[CpiObservation],
    registry: CpiSeriesRegistry,
    config: CpiCoverageConfig,
) -> None:
    original = observations.copy()

    validate_cpi_coverage(
        observations,
        registry,
        config,
    )

    assert observations == original
