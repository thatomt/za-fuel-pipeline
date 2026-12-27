from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest

from za_fuel_pipeline.extract.cpi_excel import METADATA_HEADERS
from za_fuel_pipeline.transform.cpi_records import CpiObservation
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
)
from za_fuel_pipeline.transform.cpi_transform import (
    get_period_dates,
    normalise_index_value,
    optional_text,
    require_text,
    select_source_series,
    transform_cpi_observations,
    transform_cpi_series,
    validate_bronze_metadata,
)


@pytest.fixture
def headline_definition() -> CpiSeries:
    """Create the headline CPI series definition."""

    return CpiSeries(
        series_id="headline_cpi",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        name="Headline CPI",
        group="headline",
    )


@pytest.fixture
def fuel_definition() -> CpiSeries:
    """Create the fuel CPI series definition."""

    return CpiSeries(
        series_id="fuel",
        source_series_id="CPS07221",
        source_category="Fuel",
        name="Fuel",
        group="transport",
    )


@pytest.fixture
def registry(
    headline_definition: CpiSeries,
    fuel_definition: CpiSeries,
) -> CpiSeriesRegistry:
    """Create a representative analytical registry."""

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
            headline_definition,
            fuel_definition,
        ),
    )


def create_source_row(
    source_id: str,
    category: str,
    source_row: int,
    observations: list[Any],
) -> dict[str, Any]:
    """Create a representative extracted CPI source row."""

    return {
        "source_row": source_row,
        "metadata": {
            "H01": "P0141",
            "H02": "Consumer Price Index",
            "H03": source_id,
            "H04": category,
            "H05": "",
            "H06": None,
            "H13": "All urban areas",
            "H17": "Index",
            "H18": "Dec 2024 = 100",
            "H24": "2008 01",
            "H25": "monthly",
        },
        "observations": observations,
    }


@pytest.fixture
def bronze_data() -> dict[str, Any]:
    """Create a synthetic CPI Bronze dataset."""

    return {
        "schema_version": "1.0",
        "source": "Statistics South Africa",
        "source_group": "inflation",
        "dataset_id": "cpi_history_test",
        "source_file": "cpi_history_test.zip",
        "source_url": "https://www.statssa.gov.za/test.zip",
        "source_sha256": "a" * 64,
        "workbook_name": "CPI history.xlsx",
        "worksheet_name": "Excel table from 2008",
        "metadata_headers": list(METADATA_HEADERS),
        "period_headers": [
            "MO012008",
            "MO022008",
            "MO032008",
        ],
        "first_period": "2008-01-01",
        "last_period": "2008-03-01",
        "total_periods": 3,
        "total_series": 3,
        "total_observations": 9,
        "series": [
            create_source_row(
                "CPS00000",
                "CPI Headline",
                14,
                [41.9, 42.2, 42.8],
            ),
            create_source_row(
                "CPS00000",
                "All Items",
                44,
                [41.9, 42.2, 42.8],
            ),
            create_source_row(
                "CPS07221",
                "Fuel",
                87,
                [34.4, 35.2, 36.1],
            ),
        ],
    }


# Required and optional metadata


def test_require_valid_text() -> None:
    assert require_text({"field": "value"}, "field") == "value"


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", 123],
)
def test_require_invalid_text(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI Bronze field",
    ):
        require_text({"field": value}, "field")


def test_require_missing_text() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI Bronze field",
    ):
        require_text({}, "field")


@pytest.mark.parametrize(
    "value",
    [None, "", "Original metadata"],
)
def test_optional_text(value: str | None) -> None:
    assert optional_text({"field": value}, "field") == value


def test_optional_text_missing_field() -> None:
    with pytest.raises(
        ValueError,
        match="Missing CPI metadata field",
    ):
        optional_text({}, "field")


def test_optional_text_invalid_type() -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI metadata field",
    ):
        optional_text({"field": 123}, "field")


# Index normalisation


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (100, Decimal("100")),
        (41.9, Decimal("41.9")),
        (Decimal("42.123"), Decimal("42.123")),
    ],
)
def test_normalise_valid_index(
    value: Any,
    expected: Decimal,
) -> None:
    result = normalise_index_value(value)

    assert isinstance(result, Decimal)
    assert result == expected


@pytest.mark.parametrize("value", [None, ""])
def test_normalise_missing_index(value: Any) -> None:
    assert normalise_index_value(value) is None


@pytest.mark.parametrize(
    "value",
    [
        "41.9",
        True,
        False,
        [],
        {},
        "invalid",
    ],
)
def test_normalise_invalid_index_type(
    value: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="Invalid CPI index value",
    ):
        normalise_index_value(value)


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        -41.9,
        float("nan"),
        float("inf"),
        float("-inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_normalise_invalid_index_value(
    value: Any,
) -> None:
    with pytest.raises(
        ValueError,
        match="CPI index must be finite and positive",
    ):
        normalise_index_value(value)


# Monthly period validation


def test_get_valid_period_dates(
    bronze_data: dict[str, Any],
) -> None:
    assert get_period_dates(bronze_data) == [
        date(2008, 1, 1),
        date(2008, 2, 1),
        date(2008, 3, 1),
    ]


@pytest.mark.parametrize(
    "field",
    ["metadata_headers", "period_headers"],
)
def test_invalid_header_collection(
    bronze_data: dict[str, Any],
    field: str,
) -> None:
    bronze_data[field] = None

    with pytest.raises(ValueError, match="must be a list"):
        get_period_dates(bronze_data)


@pytest.mark.parametrize(
    "headers",
    [
        [],
        ["INVALID"],
        ["MO132008"],
        ["MO012008", "MO012008"],
        ["MO012008", "MO032008"],
        ["MO022008", "MO012008"],
    ],
)
def test_invalid_period_headers(
    bronze_data: dict[str, Any],
    headers: list[str],
) -> None:
    bronze_data["period_headers"] = headers

    with pytest.raises(ValueError):
        get_period_dates(bronze_data)


@pytest.mark.parametrize(
    "count",
    [2, 4, "3", True],
)
def test_invalid_period_count(
    bronze_data: dict[str, Any],
    count: Any,
) -> None:
    bronze_data["total_periods"] = count

    with pytest.raises(
        ValueError,
        match="CPI period count does not match",
    ):
        get_period_dates(bronze_data)


def test_invalid_first_period(
    bronze_data: dict[str, Any],
) -> None:
    bronze_data["first_period"] = "2008-02-01"

    with pytest.raises(
        ValueError,
        match="CPI first period does not match",
    ):
        get_period_dates(bronze_data)


def test_invalid_last_period(
    bronze_data: dict[str, Any],
) -> None:
    bronze_data["last_period"] = "2008-04-01"

    with pytest.raises(
        ValueError,
        match="CPI last period does not match",
    ):
        get_period_dates(bronze_data)


# Bronze metadata validation


def test_valid_bronze_metadata(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    validate_bronze_metadata(bronze_data, registry)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "schema_version",
            "2.0",
            "Unsupported CPI Bronze schema version",
        ),
        (
            "source",
            "Incorrect provider",
            "CPI Bronze provider does not match",
        ),
        (
            "source_group",
            "fuel_prices",
            "CPI Bronze source group does not match",
        ),
    ],
)
def test_invalid_bronze_metadata(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    field: str,
    value: str,
    message: str,
) -> None:
    bronze_data[field] = value

    with pytest.raises(ValueError, match=message):
        validate_bronze_metadata(bronze_data, registry)


@pytest.mark.parametrize(
    "field",
    [
        "dataset_id",
        "source_file",
        "source_url",
        "source_sha256",
        "workbook_name",
        "worksheet_name",
    ],
)
def test_missing_bronze_metadata(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    field: str,
) -> None:
    del bronze_data[field]

    with pytest.raises(
        ValueError,
        match=f"Invalid CPI Bronze field: {field}",
    ):
        validate_bronze_metadata(bronze_data, registry)


# Source series selection


def test_select_correct_headline_series(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    result = select_source_series(
        bronze_data["series"],
        headline_definition,
        registry,
    )

    assert result["source_row"] == 14
    assert result["metadata"]["H04"] == "CPI Headline"


def test_select_correct_fuel_series(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    fuel_definition: CpiSeries,
) -> None:
    result = select_source_series(
        bronze_data["series"],
        fuel_definition,
        registry,
    )

    assert result["source_row"] == 87


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("H01", "P0000"),
        ("H03", "UNKNOWN"),
        ("H04", "Incorrect category"),
        ("H13", "Total country"),
        ("H17", "Percentage"),
        ("H18", "Dec 2025 = 100"),
        ("H25", "annual"),
    ],
)
def test_source_metadata_mismatch(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
    field: str,
    value: str,
) -> None:
    row = bronze_data["series"][0]
    row["metadata"][field] = value

    with pytest.raises(
        ValueError,
        match="No matching CPI source series",
    ):
        select_source_series(
            [row],
            headline_definition,
            registry,
        )


def test_missing_source_series(
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    with pytest.raises(
        ValueError,
        match="No matching CPI source series",
    ):
        select_source_series(
            [],
            headline_definition,
            registry,
        )


def test_ambiguous_source_series(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    row = bronze_data["series"][0]

    with pytest.raises(
        ValueError,
        match="Ambiguous CPI source series",
    ):
        select_source_series(
            [row, deepcopy(row)],
            headline_definition,
            registry,
        )


def test_invalid_source_row_object(
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    rows: Any = ["invalid row"]

    with pytest.raises(
        ValueError,
        match="Each CPI source series must be an object",
    ):
        select_source_series(
            rows,
            headline_definition,
            registry,
        )


def test_invalid_source_metadata_object(
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    with pytest.raises(
        ValueError,
        match="CPI source series metadata must be an object",
    ):
        select_source_series(
            [{"metadata": None}],
            headline_definition,
            registry,
        )


# Individual series transformation


def test_transform_single_series(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
) -> None:
    records = transform_cpi_series(
        bronze_data,
        bronze_data["series"][0],
        headline_definition,
        get_period_dates(bronze_data),
    )

    assert len(records) == 3
    assert all(isinstance(record, CpiObservation) for record in records)

    assert [record.index_value for record in records] == [
        Decimal("41.9"),
        Decimal("42.2"),
        Decimal("42.8"),
    ]

    assert records[0].source_row == 14
    assert records[0].source_period_header == "MO012008"


@pytest.mark.parametrize(
    "source_row",
    [0, 1, -1, "14", True, None],
)
def test_invalid_source_row_number(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
    source_row: Any,
) -> None:
    row = bronze_data["series"][0]
    row["source_row"] = source_row

    with pytest.raises(
        ValueError,
        match="Invalid CPI source row",
    ):
        transform_cpi_series(
            bronze_data,
            row,
            headline_definition,
            get_period_dates(bronze_data),
        )


def test_transform_invalid_metadata_object(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
) -> None:
    row = bronze_data["series"][0]
    row["metadata"] = None

    with pytest.raises(
        ValueError,
        match="CPI source series metadata must be an object",
    ):
        transform_cpi_series(
            bronze_data,
            row,
            headline_definition,
            get_period_dates(bronze_data),
        )


def test_invalid_observation_collection(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
) -> None:
    row = bronze_data["series"][0]
    row["observations"] = None

    with pytest.raises(
        ValueError,
        match="CPI observations must be a list",
    ):
        transform_cpi_series(
            bronze_data,
            row,
            headline_definition,
            get_period_dates(bronze_data),
        )


@pytest.mark.parametrize(
    "observations",
    [
        [],
        [41.9],
        [41.9, 42.2, 42.8, 43.0],
    ],
)
def test_observation_count_mismatch(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
    observations: list[float],
) -> None:
    row = bronze_data["series"][0]
    row["observations"] = observations

    with pytest.raises(
        ValueError,
        match="CPI observation count mismatch",
    ):
        transform_cpi_series(
            bronze_data,
            row,
            headline_definition,
            get_period_dates(bronze_data),
        )


def test_invalid_observation_error_context(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
) -> None:
    row = bronze_data["series"][0]
    row["observations"][1] = -42.2

    with pytest.raises(
        ValueError,
        match="Invalid observation for headline_cpi at MO022008",
    ):
        transform_cpi_series(
            bronze_data,
            row,
            headline_definition,
            get_period_dates(bronze_data),
        )


@pytest.mark.parametrize("missing_value", [None, ""])
def test_missing_observation_preserved(
    bronze_data: dict[str, Any],
    headline_definition: CpiSeries,
    missing_value: Any,
) -> None:
    row = bronze_data["series"][0]
    row["observations"][1] = missing_value

    records = transform_cpi_series(
        bronze_data,
        row,
        headline_definition,
        get_period_dates(bronze_data),
    )

    missing = records[1]

    assert len(records) == 3
    assert missing.is_missing is True
    assert missing.index_value is None
    assert missing.raw_index_value is None
    assert missing.observation_date == date(2008, 2, 1)
    assert missing.source_period_header == "MO022008"


# Complete dataset transformation


def test_transform_complete_dataset(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(
        bronze_data,
        registry,
    )

    assert len(records) == 6

    assert {record.series_id for record in records} == {"headline_cpi", "fuel"}

    assert len({record.primary_key for record in records}) == 6


def test_transformation_is_sorted(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(
        bronze_data,
        registry,
    )

    assert records == sorted(
        records,
        key=lambda record: record.primary_key,
    )


def test_transformation_is_deterministic(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    first = transform_cpi_observations(bronze_data, registry)

    second = transform_cpi_observations(bronze_data, registry)

    assert first == second


def test_transformation_does_not_modify_bronze(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    original = deepcopy(bronze_data)

    transform_cpi_observations(bronze_data, registry)

    assert bronze_data == original


def test_source_row_order_does_not_affect_output(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    original = transform_cpi_observations(bronze_data, registry)

    bronze_data["series"].reverse()

    reordered = transform_cpi_observations(bronze_data, registry)

    assert original == reordered


def test_registry_order_does_not_affect_output(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    original = transform_cpi_observations(bronze_data, registry)

    reversed_registry = replace(
        registry,
        series=tuple(reversed(registry.series)),
    )

    reordered = transform_cpi_observations(
        bronze_data,
        reversed_registry,
    )

    assert original == reordered


def test_duplicate_headline_source_excluded(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(bronze_data, registry)

    headline = [record for record in records if record.series_id == "headline_cpi"]

    assert len(headline) == 3
    assert all(record.source_row == 14 for record in headline)

    assert all(record.source_row != 44 for record in records)


def test_inflation_fields_initially_empty(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(bronze_data, registry)

    assert all(
        record.mom_inflation_pct is None and record.yoy_inflation_pct is None
        for record in records
    )


def test_transformation_preserves_lineage(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(bronze_data, registry)

    for record in records:
        assert record.source_dataset_id == bronze_data["dataset_id"]
        assert record.source_file == bronze_data["source_file"]
        assert record.source_url == bronze_data["source_url"]
        assert record.source_sha256 == bronze_data["source_sha256"]
        assert record.source_workbook == bronze_data["workbook_name"]
        assert record.source_worksheet == bronze_data["worksheet_name"]

        assert record.source_period_header == (f"MO{record.month:02d}{record.year}")


def test_transformation_preserves_source_metadata(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    records = transform_cpi_observations(bronze_data, registry)

    for record in records:
        assert record.source_description == ""
        assert record.source_detail is None
        assert record.geography == "All urban areas"
        assert record.measurement_type == "Index"
        assert record.index_base_period == "Dec 2024 = 100"
        assert record.frequency == "monthly"
        assert record.source_start_period == "2008 01"


@pytest.mark.parametrize(
    "series",
    [None, [], {}, "invalid"],
)
def test_invalid_bronze_series_collection(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    series: Any,
) -> None:
    bronze_data["series"] = series

    with pytest.raises(
        ValueError,
        match="CPI Bronze series must be a non-empty list",
    ):
        transform_cpi_observations(bronze_data, registry)


@pytest.mark.parametrize(
    "count",
    [0, 2, 4, "3", True],
)
def test_invalid_bronze_series_count(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    count: Any,
) -> None:
    bronze_data["total_series"] = count

    with pytest.raises(
        ValueError,
        match="CPI Bronze series count does not match",
    ):
        transform_cpi_observations(bronze_data, registry)


def test_transformation_record_count_mismatch(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
) -> None:
    with (
        patch(
            "za_fuel_pipeline.transform.cpi_transform.transform_cpi_series",
            return_value=[],
        ),
        pytest.raises(
            ValueError,
            match="CPI transformation record count mismatch",
        ),
    ):
        transform_cpi_observations(bronze_data, registry)


def test_duplicate_primary_keys_rejected(
    bronze_data: dict[str, Any],
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    duplicate_registry = replace(
        registry,
        series=(
            headline_definition,
            headline_definition,
        ),
    )

    with pytest.raises(
        ValueError,
        match="Duplicate CPI observation primary keys",
    ):
        transform_cpi_observations(
            bronze_data,
            duplicate_registry,
        )
