from collections import Counter
from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest
from sqlalchemy import String

from za_fuel_pipeline.database.cpi_series_records import (
    CLASSIFICATION_FIELDS,
    FIELD_LENGTHS,
    INDEX_UNIT,
    CpiSeriesDimensionRecord,
    CpiSeriesReconciliationReport,
    build_cpi_series_lookup,
    build_cpi_series_record,
    enforce_cpi_series_reconciliation,
    generate_cpi_series_dimension,
    reconcile_cpi_observation,
    reconcile_cpi_series,
    validate_cpi_series_dimension,
    validate_cpi_series_record,
    validate_text,
)
from za_fuel_pipeline.database.schema import dim_cpi_series
from za_fuel_pipeline.transform.cpi_series import (
    CpiSeries,
    CpiSeriesRegistry,
    load_cpi_series_registry,
)

EXPECTED_SERIES_IDS = (
    "cereal_products",
    "cold_beverages",
    "fish_and_seafood",
    "food",
    "food_and_non_alcoholic_beverages",
    "fruits_and_nuts",
    "fuel",
    "headline_cpi",
    "hot_beverages",
    "meat",
    "milk_dairy_and_eggs",
    "non_alcoholic_beverages",
    "oils_and_fats",
    "other_food",
    "sugar_confectionery_and_desserts",
    "transport",
    "vegetables",
)

EXPECTED_GROUP_COUNTS = {
    "headline": 1,
    "food_and_beverages": 1,
    "food": 10,
    "beverages": 3,
    "transport": 2,
}


@pytest.fixture
def registry() -> CpiSeriesRegistry:
    return load_cpi_series_registry()


@pytest.fixture
def headline_definition() -> CpiSeries:
    return CpiSeries(
        series_id="headline_cpi",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        name="Headline CPI",
        group="headline",
    )


@pytest.fixture
def headline_record(
    headline_definition: CpiSeries,
    registry: CpiSeriesRegistry,
) -> CpiSeriesDimensionRecord:
    return build_cpi_series_record(
        headline_definition,
        registry,
    )


@pytest.fixture
def records(
    registry: CpiSeriesRegistry,
) -> list[CpiSeriesDimensionRecord]:
    return generate_cpi_series_dimension(registry)


@pytest.fixture
def lookup(
    records: list[CpiSeriesDimensionRecord],
) -> dict[str, CpiSeriesDimensionRecord]:
    return build_cpi_series_lookup(records)


@pytest.fixture
def headline_observation() -> dict[str, Any]:
    return {
        "series_id": "headline_cpi",
        "series_name": "Headline CPI",
        "series_group": "headline",
        "source_series_id": "CPS00000",
        "source_category": "CPI Headline",
        "geography": "All urban areas",
        "measurement_type": "Index",
        "index_base_period": "Dec 2024 = 100",
        "frequency": "monthly",
    }


@pytest.fixture
def observations(
    records: list[CpiSeriesDimensionRecord],
) -> list[dict[str, Any]]:
    return [
        {
            "series_id": record.series_id,
            **{
                field_name: getattr(record, field_name)
                for field_name in CLASSIFICATION_FIELDS
            },
        }
        for record in records
    ]


# Text validation


@pytest.mark.parametrize(
    "value",
    ["headline_cpi", "Headline CPI", "CPS00000", "Index"],
)
def test_valid_text(value: str) -> None:
    validate_text(value, "test_field", 100)


@pytest.mark.parametrize(
    "value",
    [None, 123, True, [], {}, "", " ", "\t", "\n"],
)
def test_invalid_text(value: Any) -> None:
    with pytest.raises(ValueError, match="nonempty text"):
        validate_text(value, "test_field", 100)


@pytest.mark.parametrize(
    "value",
    [" headline", "headline ", "\theadline", "headline\n"],
)
def test_surrounding_whitespace(value: str) -> None:
    with pytest.raises(
        ValueError,
        match="surrounding whitespace",
    ):
        validate_text(value, "test_field", 100)


def test_null_character() -> None:
    with pytest.raises(ValueError, match="null character"):
        validate_text("head\x00line", "test_field", 100)


def test_text_length_boundary() -> None:
    validate_text("a" * 100, "test_field", 100)


def test_text_exceeds_length() -> None:
    with pytest.raises(ValueError, match="exceeds"):
        validate_text("a" * 101, "test_field", 100)


# Record generation


def test_index_unit() -> None:
    assert INDEX_UNIT == "index_points"


def test_build_headline_record(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    assert headline_record == CpiSeriesDimensionRecord(
        series_id="headline_cpi",
        series_name="Headline CPI",
        series_group="headline",
        source_series_id="CPS00000",
        source_category="CPI Headline",
        publication_code="P0141",
        geography="All urban areas",
        measurement_type="Index",
        index_base_period="Dec 2024 = 100",
        frequency="monthly",
        index_unit="index_points",
    )


def test_business_key(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    assert headline_record.business_key == "headline_cpi"


def test_source_selector(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    assert headline_record.source_selector == (
        "P0141",
        "CPS00000",
        "CPI Headline",
        "All urban areas",
        "Index",
        "Dec 2024 = 100",
        "monthly",
    )


def test_record_is_immutable(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        headline_record.geography = "Total country"  # type: ignore[misc]


def test_record_dictionary_is_independent(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    values = headline_record.to_dict()
    values["series_name"] = "Changed"

    assert headline_record.series_name == "Headline CPI"


def test_record_schema_compatibility(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    expected = set(dim_cpi_series.columns.keys()) - {"cpi_series_key"}

    for record in records:
        assert set(record.to_dict()) == expected


def test_field_lengths_match_schema() -> None:
    for field_name, expected_length in FIELD_LENGTHS.items():
        column_type = dim_cpi_series.c[field_name].type

        assert isinstance(column_type, String)
        assert column_type.length == expected_length


def test_records_preserve_registry_definitions(
    registry: CpiSeriesRegistry,
    records: list[CpiSeriesDimensionRecord],
) -> None:
    lookup = build_cpi_series_lookup(records)

    for definition in registry.series:
        record = lookup[definition.series_id]

        assert record.series_id == definition.series_id
        assert record.series_name == definition.name
        assert record.series_group == definition.group
        assert record.source_series_id == definition.source_series_id
        assert record.source_category == definition.source_category
        assert record.publication_code == registry.publication_code
        assert record.geography == registry.geography
        assert record.measurement_type == registry.measurement_type
        assert record.index_base_period == registry.index_base_period
        assert record.frequency == registry.frequency
        assert record.index_unit == INDEX_UNIT


def test_build_rejects_invalid_definition(
    headline_definition: CpiSeries,
    registry: CpiSeriesRegistry,
) -> None:
    invalid = replace(
        headline_definition,
        group="unknown",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported CPI series group",
    ):
        build_cpi_series_record(invalid, registry)


def test_build_rejects_invalid_registry_metadata(
    headline_definition: CpiSeries,
    registry: CpiSeriesRegistry,
) -> None:
    invalid = replace(
        registry,
        geography="Total country",
    )

    with pytest.raises(ValueError, match="Invalid CPI metadata"):
        build_cpi_series_record(
            headline_definition,
            invalid,
        )


# Individual record validation


def test_valid_record(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    validate_cpi_series_record(headline_record)


@pytest.mark.parametrize("field_name", tuple(FIELD_LENGTHS))
@pytest.mark.parametrize(
    "invalid_value",
    [None, 123, True, "", " "],
)
def test_invalid_record_field_values(
    headline_record: CpiSeriesDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid = replace(
        headline_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError):
        validate_cpi_series_record(invalid)


@pytest.mark.parametrize(
    ("field_name", "max_length"),
    FIELD_LENGTHS.items(),
)
def test_record_field_length_limits(
    headline_record: CpiSeriesDimensionRecord,
    field_name: str,
    max_length: int,
) -> None:
    invalid = replace(
        headline_record,
        **{field_name: "a" * (max_length + 1)},
    )

    with pytest.raises(ValueError, match="exceeds"):
        validate_cpi_series_record(invalid)


@pytest.mark.parametrize(
    "series_id",
    [
        "Headline_CPI",
        "1headline",
        "headline-cpi",
        "headline cpi",
        "_headline",
    ],
)
def test_invalid_internal_series_ids(
    headline_record: CpiSeriesDimensionRecord,
    series_id: str,
) -> None:
    invalid = replace(
        headline_record,
        series_id=series_id,
    )

    with pytest.raises(
        ValueError,
        match="Invalid internal CPI series ID",
    ):
        validate_cpi_series_record(invalid)


@pytest.mark.parametrize(
    "source_series_id",
    ["cps00000", "CPS-00000", "CPS 00000", "CPS_00000"],
)
def test_invalid_source_series_ids(
    headline_record: CpiSeriesDimensionRecord,
    source_series_id: str,
) -> None:
    invalid = replace(
        headline_record,
        source_series_id=source_series_id,
    )

    with pytest.raises(
        ValueError,
        match="Invalid source CPI series ID",
    ):
        validate_cpi_series_record(invalid)


@pytest.mark.parametrize(
    "group",
    tuple(EXPECTED_GROUP_COUNTS),
)
def test_supported_groups(
    headline_record: CpiSeriesDimensionRecord,
    group: str,
) -> None:
    record = replace(
        headline_record,
        series_group=group,
    )

    validate_cpi_series_record(record)


def test_unsupported_group(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    invalid = replace(
        headline_record,
        series_group="unknown",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported CPI series group",
    ):
        validate_cpi_series_record(invalid)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("publication_code", "P9999"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2020 = 100"),
        ("frequency", "quarterly"),
    ],
)
def test_invalid_metadata(
    headline_record: CpiSeriesDimensionRecord,
    field_name: str,
    invalid_value: str,
) -> None:
    invalid = replace(
        headline_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(
        ValueError,
        match=f"Invalid CPI metadata: {field_name}",
    ):
        validate_cpi_series_record(invalid)


def test_invalid_index_unit(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    invalid = replace(
        headline_record,
        index_unit="percentage",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported CPI index unit",
    ):
        validate_cpi_series_record(invalid)


# Dimension generation


def test_dimension_count(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert len(records) == 17


def test_dimension_series_ids(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert tuple(record.series_id for record in records) == EXPECTED_SERIES_IDS


def test_unique_business_keys(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert len({record.business_key for record in records}) == 17


def test_unique_source_selectors(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert len({record.source_selector for record in records}) == 17


def test_group_distribution(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    counts = Counter(record.series_group for record in records)

    assert counts == EXPECTED_GROUP_COUNTS


def test_generation_is_deterministic(
    registry: CpiSeriesRegistry,
) -> None:
    assert generate_cpi_series_dimension(registry) == (
        generate_cpi_series_dimension(registry)
    )


def test_generation_is_order_independent(
    registry: CpiSeriesRegistry,
) -> None:
    reversed_registry = replace(
        registry,
        series=tuple(reversed(registry.series)),
    )

    assert generate_cpi_series_dimension(
        reversed_registry
    ) == generate_cpi_series_dimension(registry)


def test_generate_single_series(
    registry: CpiSeriesRegistry,
    headline_definition: CpiSeries,
) -> None:
    single_registry = replace(
        registry,
        series=(headline_definition,),
    )

    records = generate_cpi_series_dimension(single_registry)

    assert len(records) == 1
    assert records[0].series_id == "headline_cpi"


def test_generate_empty_dimension(
    registry: CpiSeriesRegistry,
) -> None:
    empty_registry = replace(
        registry,
        series=(),
    )

    with pytest.raises(ValueError, match="must not be empty"):
        generate_cpi_series_dimension(empty_registry)


# Dimension validation


def test_valid_dimension(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    validate_cpi_series_dimension(records)


def test_dimension_accepts_iterators(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    validate_cpi_series_dimension(iter(records))


def test_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_cpi_series_dimension([])


def test_duplicate_business_key(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate CPI series ID",
    ):
        validate_cpi_series_dimension([headline_record, headline_record])


def test_duplicate_source_selector(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    duplicate = replace(
        headline_record,
        series_id="duplicate_headline",
    )

    with pytest.raises(
        ValueError,
        match="Duplicate CPI source selector",
    ):
        validate_cpi_series_dimension([headline_record, duplicate])


def test_same_source_id_different_category(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    alternative = replace(
        headline_record,
        series_id="alternative_headline",
        series_name="Alternative headline",
        source_category="All Items",
    )

    assert headline_record.source_series_id == alternative.source_series_id

    assert headline_record.source_selector != alternative.source_selector

    validate_cpi_series_dimension([headline_record, alternative])


def test_dimension_rejects_invalid_record(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    invalid = replace(
        headline_record,
        frequency="daily",
    )

    with pytest.raises(ValueError, match="Invalid CPI metadata"):
        validate_cpi_series_dimension([invalid])


# Lookup construction


def test_lookup_contains_all_series(
    lookup: dict[str, CpiSeriesDimensionRecord],
) -> None:
    assert set(lookup) == set(EXPECTED_SERIES_IDS)


def test_lookup_returns_correct_record(
    lookup: dict[str, CpiSeriesDimensionRecord],
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    assert lookup["headline_cpi"] == headline_record


def test_lookup_accepts_iterators(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert build_cpi_series_lookup(iter(records)) == build_cpi_series_lookup(records)


def test_lookup_rejects_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_cpi_series_lookup([])


def test_lookup_rejects_duplicates(
    headline_record: CpiSeriesDimensionRecord,
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate CPI series ID",
    ):
        build_cpi_series_lookup([headline_record, headline_record])


# Observation reconciliation


def test_reconcile_valid_observation(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
) -> None:
    assert (
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )
        == "headline_cpi"
    )


@pytest.mark.parametrize(
    "series_id",
    [None, "", " ", 123, True],
)
def test_reconcile_invalid_series_id(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
    series_id: Any,
) -> None:
    headline_observation["series_id"] = series_id

    with pytest.raises(ValueError, match="no series ID"):
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )


def test_reconcile_unknown_series(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
) -> None:
    headline_observation["series_id"] = "unknown_cpi"

    with pytest.raises(ValueError, match="Unknown CPI series"):
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("series_name", "Incorrect name"),
        ("series_group", "transport"),
        ("source_series_id", "CPS99999"),
        ("source_category", "All Items"),
        ("geography", "Total country"),
        ("measurement_type", "Percentage"),
        ("index_base_period", "Dec 2020 = 100"),
        ("frequency", "quarterly"),
    ],
)
def test_reconcile_classification_mismatch(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
    field_name: str,
    invalid_value: str,
) -> None:
    headline_observation[field_name] = invalid_value

    with pytest.raises(
        ValueError,
        match=f"classification mismatch.*{field_name}",
    ):
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )


@pytest.mark.parametrize(
    "field_name",
    ["series_id", *CLASSIFICATION_FIELDS],
)
def test_reconcile_missing_field(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
    field_name: str,
) -> None:
    del headline_observation[field_name]

    with pytest.raises(ValueError):
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )


def test_reconcile_missing_index_observation(
    headline_observation: dict[str, Any],
    lookup: dict[str, CpiSeriesDimensionRecord],
) -> None:
    headline_observation["is_missing"] = True
    headline_observation["index_value"] = None

    assert (
        reconcile_cpi_observation(
            headline_observation,
            lookup,
        )
        == "headline_cpi"
    )


# Complete reconciliation


def test_reconcile_all_series(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        observations,
        records,
    )

    assert report.total_observations == 17
    assert report.dimension_series_count == 17
    assert report.observed_series_count == 17
    assert report.missing_series == ()
    assert report.passed is True

    assert report.observations_by_series == {
        series_id: 1 for series_id in EXPECTED_SERIES_IDS
    }


def test_reconcile_full_history_shape(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        observations * 227,
        records,
    )

    assert report.total_observations == 3859
    assert report.dimension_series_count == 17
    assert report.observed_series_count == 17
    assert report.missing_series == ()
    assert report.passed is True

    assert report.observations_by_series == {
        series_id: 227 for series_id in EXPECTED_SERIES_IDS
    }


def test_reconcile_accepts_iterators(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        iter(observations),
        iter(records),
    )

    assert report.passed is True


def test_reconcile_is_order_independent(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    assert reconcile_cpi_series(
        observations,
        records,
    ) == reconcile_cpi_series(
        reversed(observations),
        reversed(records),
    )


def test_reconcile_missing_series(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        observations[:-1],
        records,
    )

    assert report.total_observations == 16
    assert report.observed_series_count == 16
    assert report.missing_series == ("vegetables",)
    assert report.passed is False


def test_reconcile_empty_observations(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series([], records)

    assert report.total_observations == 0
    assert report.observed_series_count == 0
    assert report.dimension_series_count == 17
    assert report.observations_by_series == {}
    assert report.missing_series == EXPECTED_SERIES_IDS
    assert report.passed is False


def test_reconcile_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        reconcile_cpi_series([], [])


def test_reconcile_corrupted_observation(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    invalid = {
        **observations[0],
        "index_base_period": "Incorrect base",
    }

    with pytest.raises(
        ValueError,
        match="classification mismatch",
    ):
        reconcile_cpi_series(
            [*observations, invalid],
            records,
        )


def test_reconcile_unequal_series_counts(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        [*observations, observations[0]],
        records,
    )

    assert report.total_observations == 18
    assert report.passed is True
    assert report.observations_by_series[observations[0]["series_id"]] == 2


# Reconciliation report integrity


@pytest.fixture
def valid_report() -> CpiSeriesReconciliationReport:
    return CpiSeriesReconciliationReport(
        total_observations=2,
        dimension_series_count=2,
        observed_series_count=2,
        observations_by_series={
            "headline_cpi": 1,
            "food": 1,
        },
        missing_series=(),
    )


def test_valid_report(
    valid_report: CpiSeriesReconciliationReport,
) -> None:
    assert valid_report.passed is True


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("total_observations", 0),
        ("total_observations", -1),
        ("total_observations", 3),
        ("dimension_series_count", 0),
        ("dimension_series_count", 3),
        ("observed_series_count", 1),
        ("missing_series", ("food",)),
        ("observations_by_series", {}),
        ("observations_by_series", {"headline_cpi": 2}),
        (
            "observations_by_series",
            {"headline_cpi": 2, "food": 0},
        ),
        (
            "observations_by_series",
            {"headline_cpi": 3, "food": -1},
        ),
        (
            "observations_by_series",
            {"headline_cpi": 2, "food": 2},
        ),
    ],
)
def test_invalid_report_integrity(
    valid_report: CpiSeriesReconciliationReport,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid = replace(
        valid_report,
        **{field_name: invalid_value},
    )

    assert invalid.passed is False


# Reconciliation enforcement


def test_enforce_successful_reconciliation(
    observations: list[dict[str, Any]],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        observations,
        records,
    )

    enforce_cpi_series_reconciliation(report)


def test_enforce_incomplete_reconciliation(
    headline_observation: dict[str, Any],
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series(
        [headline_observation],
        records,
    )

    assert len(report.missing_series) == 16

    with pytest.raises(
        ValueError,
        match="CPI series reconciliation failed",
    ):
        enforce_cpi_series_reconciliation(report)


def test_enforce_empty_reconciliation(
    records: list[CpiSeriesDimensionRecord],
) -> None:
    report = reconcile_cpi_series([], records)

    with pytest.raises(
        ValueError,
        match="CPI series reconciliation failed",
    ):
        enforce_cpi_series_reconciliation(report)
