from dataclasses import FrozenInstanceError, asdict, fields, replace
from datetime import date
from decimal import Decimal

import pytest

from za_fuel_pipeline.transform.cpi_records import CpiObservation


@pytest.fixture
def observation() -> CpiObservation:
    """Create a representative monthly CPI observation."""

    return CpiObservation(
        observation_date=date(2008, 1, 1),
        year=2008,
        month=1,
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
        raw_index_value="41.9",
        index_value=Decimal("41.9"),
        mom_inflation_pct=None,
        yoy_inflation_pct=None,
        is_missing=False,
        source_dataset_id="cpi_history_202611",
        source_file="cpi_history_202611.zip",
        source_url="https://www.statssa.gov.za/example.zip",
        source_sha256="a" * 64,
        source_workbook="CPI history.xlsx",
        source_worksheet="Excel table from 2008",
        source_row=14,
        source_period_header="MO012008",
    )


# Model structure


def test_create_observation(
    observation: CpiObservation,
) -> None:
    assert isinstance(observation, CpiObservation)
    assert observation.series_id == "headline_cpi"
    assert observation.series_name == "Headline CPI"
    assert observation.series_group == "headline"


def test_observation_field_count(
    observation: CpiObservation,
) -> None:
    assert len(fields(observation)) == 28


def test_temporal_fields(
    observation: CpiObservation,
) -> None:
    assert observation.observation_date == date(2008, 1, 1)
    assert observation.year == 2008
    assert observation.month == 1


def test_series_metadata(
    observation: CpiObservation,
) -> None:
    assert observation.source_series_id == "CPS00000"
    assert observation.source_category == "CPI Headline"
    assert observation.geography == "All urban areas"
    assert observation.measurement_type == "Index"
    assert observation.index_base_period == "Dec 2024 = 100"
    assert observation.frequency == "monthly"
    assert observation.source_start_period == "2008 01"


def test_index_decimal_precision(
    observation: CpiObservation,
) -> None:
    assert isinstance(observation.index_value, Decimal)
    assert observation.index_value == Decimal("41.9")
    assert observation.raw_index_value == "41.9"


# Primary key


def test_primary_key(
    observation: CpiObservation,
) -> None:
    assert observation.primary_key == (
        date(2008, 1, 1),
        "headline_cpi",
    )


def test_primary_key_different_date(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        observation_date=date(2008, 2, 1),
        month=2,
        source_period_header="MO022008",
    )

    assert updated.primary_key != observation.primary_key


def test_primary_key_different_series(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        series_id="fuel",
    )

    assert updated.primary_key != observation.primary_key


def test_primary_key_unchanged_by_index(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        raw_index_value="42.2",
        index_value=Decimal("42.2"),
    )

    assert updated.primary_key == observation.primary_key


# Immutability


def test_observation_is_immutable(
    observation: CpiObservation,
) -> None:
    with pytest.raises(FrozenInstanceError):
        observation.index_value = Decimal("100")  # type: ignore[misc]


def test_primary_key_fields_are_immutable(
    observation: CpiObservation,
) -> None:
    with pytest.raises(FrozenInstanceError):
        observation.series_id = "fuel"  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        observation.observation_date = date(2026, 1, 1)  # type: ignore[misc]


def test_replace_creates_new_observation(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        mom_inflation_pct=Decimal("0.75"),
    )

    assert updated is not observation
    assert observation.mom_inflation_pct is None
    assert updated.mom_inflation_pct == Decimal("0.75")


# Missing observations


def test_available_index(
    observation: CpiObservation,
) -> None:
    assert observation.is_missing is False
    assert observation.index_value is not None
    assert observation.raw_index_value is not None


def test_missing_index(
    observation: CpiObservation,
) -> None:
    missing = replace(
        observation,
        raw_index_value=None,
        index_value=None,
        is_missing=True,
    )

    assert missing.is_missing is True
    assert missing.index_value is None
    assert missing.raw_index_value is None
    assert missing.has_mom_inflation is False
    assert missing.has_yoy_inflation is False


def test_nullable_source_metadata(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        source_description=None,
        source_detail=None,
    )

    assert updated.source_description is None
    assert updated.source_detail is None


def test_empty_source_description_preserved(
    observation: CpiObservation,
) -> None:
    assert observation.source_description == ""
    assert observation.source_detail is None


# Inflation availability


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        (Decimal("0"), True),
        (Decimal("1.25"), True),
        (Decimal("-0.75"), True),
    ],
)
def test_mom_inflation_availability(
    observation: CpiObservation,
    value: Decimal | None,
    expected: bool,
) -> None:
    updated = replace(
        observation,
        mom_inflation_pct=value,
    )

    assert updated.has_mom_inflation is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        (Decimal("0"), True),
        (Decimal("5.25"), True),
        (Decimal("-1.50"), True),
    ],
)
def test_yoy_inflation_availability(
    observation: CpiObservation,
    value: Decimal | None,
    expected: bool,
) -> None:
    updated = replace(
        observation,
        yoy_inflation_pct=value,
    )

    assert updated.has_yoy_inflation is expected


def test_inflation_availability_is_independent(
    observation: CpiObservation,
) -> None:
    monthly = replace(
        observation,
        mom_inflation_pct=Decimal("0.75"),
    )

    annual = replace(
        observation,
        yoy_inflation_pct=Decimal("4.50"),
    )

    assert monthly.has_mom_inflation is True
    assert monthly.has_yoy_inflation is False

    assert annual.has_mom_inflation is False
    assert annual.has_yoy_inflation is True


# Source lineage


def test_source_lineage(
    observation: CpiObservation,
) -> None:
    assert observation.source_dataset_id == "cpi_history_202611"
    assert observation.source_file == "cpi_history_202611.zip"
    assert observation.source_url.startswith("https://")
    assert observation.source_sha256 == "a" * 64
    assert observation.source_workbook == "CPI history.xlsx"
    assert observation.source_worksheet == "Excel table from 2008"
    assert observation.source_row == 14
    assert observation.source_period_header == "MO012008"


def test_replace_preserves_source_lineage(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        mom_inflation_pct=Decimal("0.75"),
        yoy_inflation_pct=Decimal("4.50"),
    )

    assert updated.source_dataset_id == observation.source_dataset_id
    assert updated.source_file == observation.source_file
    assert updated.source_url == observation.source_url
    assert updated.source_sha256 == observation.source_sha256
    assert updated.source_workbook == observation.source_workbook
    assert updated.source_worksheet == observation.source_worksheet
    assert updated.source_row == observation.source_row
    assert updated.source_period_header == observation.source_period_header


# Dictionary conversion and equality


def test_observation_as_dictionary(
    observation: CpiObservation,
) -> None:
    result = asdict(observation)

    assert len(result) == 28
    assert result["series_id"] == "headline_cpi"
    assert result["index_value"] == Decimal("41.9")
    assert result["observation_date"] == date(2008, 1, 1)
    assert result["source_row"] == 14


def test_dictionary_excludes_computed_properties(
    observation: CpiObservation,
) -> None:
    result = asdict(observation)

    assert "primary_key" not in result
    assert "has_mom_inflation" not in result
    assert "has_yoy_inflation" not in result


def test_observation_equality(
    observation: CpiObservation,
) -> None:
    duplicate = replace(observation)

    assert duplicate == observation
    assert duplicate is not observation


def test_observation_inequality(
    observation: CpiObservation,
) -> None:
    updated = replace(
        observation,
        index_value=Decimal("42.2"),
        raw_index_value="42.2",
    )

    assert updated != observation
