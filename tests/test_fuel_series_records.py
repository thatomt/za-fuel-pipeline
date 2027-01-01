from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest

from za_fuel_pipeline.database.fuel_series_records import (
    CLASSIFICATION_FIELDS,
    FUEL_GRADES,
    FUEL_PRICE_BASES,
    SUPPORTED_REGIONS,
    FuelSeriesDimensionRecord,
    FuelSeriesReconciliationReport,
    build_fuel_series_lookup,
    build_fuel_series_record,
    enforce_fuel_series_reconciliation,
    generate_fuel_series_dimension,
    generate_series_name,
    reconcile_fuel_observation,
    reconcile_fuel_series,
    validate_fuel_series_dimension,
    validate_fuel_series_record,
)
from za_fuel_pipeline.database.schema import dim_fuel_series
from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    FuelSeries,
)

EXPECTED_SERIES_IDS = (
    "diesel_500ppm_coastal",
    "diesel_500ppm_inland",
    "paraffin_coastal",
    "paraffin_inland",
    "petrol_93_inland",
    "petrol_95_coastal",
    "petrol_95_inland",
)

EXPECTED_SERIES_NAMES = {
    "diesel_500ppm_coastal": "Diesel 500ppm - Coastal",
    "diesel_500ppm_inland": "Diesel 500ppm - Inland",
    "paraffin_coastal": "Illuminating Paraffin - Coastal",
    "paraffin_inland": "Illuminating Paraffin - Inland",
    "petrol_93_inland": "Petrol 93 - Inland",
    "petrol_95_coastal": "Petrol 95 - Coastal",
    "petrol_95_inland": "Petrol 95 - Inland",
}


@pytest.fixture
def petrol_definition() -> FuelSeries:
    return FuelSeries(
        source_column=3,
        series_id="petrol_95_inland",
        fuel_type="petrol",
        fuel_grade="95",
        region="inland",
        price_basis="retail",
    )


@pytest.fixture
def petrol_record(
    petrol_definition: FuelSeries,
) -> FuelSeriesDimensionRecord:
    return build_fuel_series_record(petrol_definition)


@pytest.fixture
def records() -> list[FuelSeriesDimensionRecord]:
    return generate_fuel_series_dimension()


@pytest.fixture
def lookup(
    records: list[FuelSeriesDimensionRecord],
) -> dict[str, FuelSeriesDimensionRecord]:
    return build_fuel_series_lookup(records)


@pytest.fixture
def petrol_observation() -> dict[str, Any]:
    return {
        "series_id": "petrol_95_inland",
        "fuel_type": "petrol",
        "fuel_grade": "95",
        "region": "inland",
        "price_basis": "retail",
    }


@pytest.fixture
def observations(
    records: list[FuelSeriesDimensionRecord],
) -> list[dict[str, Any]]:
    return [
        {
            "series_id": record.series_id,
            "fuel_type": record.fuel_type,
            "fuel_grade": record.fuel_grade,
            "region": record.region,
            "price_basis": record.price_basis,
        }
        for record in records
    ]


# Supported classifications


def test_supported_fuel_types() -> None:
    assert set(FUEL_GRADES) == {
        "petrol",
        "diesel",
        "paraffin",
    }


def test_supported_petrol_grades() -> None:
    assert FUEL_GRADES["petrol"] == {"93", "95"}


def test_supported_diesel_grades() -> None:
    assert FUEL_GRADES["diesel"] == {"50ppm", "500ppm"}


def test_supported_paraffin_grades() -> None:
    assert FUEL_GRADES["paraffin"] == {"illuminating"}


def test_supported_regions() -> None:
    assert SUPPORTED_REGIONS == {"inland", "coastal"}


def test_supported_price_bases() -> None:
    assert FUEL_PRICE_BASES == {
        "petrol": {"retail"},
        "diesel": {"wholesale"},
        "paraffin": {
            "retail",
            "wholesale",
            "unverified",
        },
    }


def test_classification_fields() -> None:
    assert CLASSIFICATION_FIELDS == (
        "fuel_type",
        "fuel_grade",
        "region",
        "price_basis",
    )


# Human-readable series names


@pytest.mark.parametrize("definition", FUEL_SERIES)
def test_generate_series_names(
    definition: FuelSeries,
) -> None:
    assert (
        generate_series_name(definition)
        == (EXPECTED_SERIES_NAMES[definition.series_id])
    )


def test_unsupported_fuel_name_generation(
    petrol_definition: FuelSeries,
) -> None:
    invalid = replace(
        petrol_definition,
        fuel_type="unknown",
    )

    with pytest.raises(ValueError, match="Unsupported fuel type"):
        generate_series_name(invalid)


# Record generation


def test_build_fuel_series_record(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    assert petrol_record == FuelSeriesDimensionRecord(
        series_id="petrol_95_inland",
        series_name="Petrol 95 - Inland",
        fuel_type="petrol",
        fuel_grade="95",
        region="inland",
        price_basis="retail",
        currency="ZAR",
        price_unit="litre",
        frequency="monthly",
    )


def test_business_key(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    assert petrol_record.business_key == "petrol_95_inland"


def test_classification_key(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    assert petrol_record.classification_key == (
        "petrol",
        "95",
        "inland",
        "retail",
    )


def test_record_is_immutable(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    with pytest.raises(FrozenInstanceError):
        petrol_record.region = "coastal"  # type: ignore[misc]


def test_record_dictionary_is_independent(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    values = petrol_record.to_dict()
    values["region"] = "coastal"

    assert petrol_record.region == "inland"


def test_record_schema_compatibility(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    expected_fields = set(dim_fuel_series.columns.keys()) - {"fuel_series_key"}

    for record in records:
        assert set(record.to_dict()) == expected_fields


@pytest.mark.parametrize("definition", FUEL_SERIES)
def test_record_preserves_source_classification(
    definition: FuelSeries,
) -> None:
    record = build_fuel_series_record(definition)

    assert record.series_id == definition.series_id
    assert record.fuel_type == definition.fuel_type
    assert record.fuel_grade == definition.fuel_grade
    assert record.region == definition.region
    assert record.price_basis == definition.price_basis


def test_build_rejects_invalid_grade(
    petrol_definition: FuelSeries,
) -> None:
    invalid = replace(
        petrol_definition,
        fuel_grade="500ppm",
    )

    with pytest.raises(ValueError, match="Invalid fuel grade"):
        build_fuel_series_record(invalid)


# Individual record validation


def test_valid_record(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    validate_fuel_series_record(petrol_record)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("series_id", ""),
        ("series_id", " "),
        ("series_id", "a" * 101),
        ("series_name", ""),
        ("series_name", "a" * 151),
        ("fuel_type", ""),
        ("fuel_type", "unknown"),
        ("fuel_type", "a" * 21),
        ("fuel_grade", ""),
        ("fuel_grade", "500ppm"),
        ("fuel_grade", "a" * 31),
        ("region", ""),
        ("region", "urban"),
        ("region", "a" * 21),
        ("price_basis", ""),
        ("price_basis", "wholesale"),
        ("price_basis", "a" * 21),
        ("currency", ""),
        ("currency", "USD"),
        ("currency", "ZARZ"),
        ("price_unit", ""),
        ("price_unit", "gallon"),
        ("price_unit", "a" * 21),
        ("frequency", ""),
        ("frequency", "daily"),
        ("frequency", "a" * 21),
    ],
)
def test_invalid_record_fields(
    petrol_record: FuelSeriesDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid = replace(
        petrol_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError):
        validate_fuel_series_record(invalid)


@pytest.mark.parametrize(
    "field_name",
    [
        "series_id",
        "series_name",
        "fuel_type",
        "fuel_grade",
        "region",
        "price_basis",
        "currency",
        "price_unit",
        "frequency",
    ],
)
@pytest.mark.parametrize("invalid_value", [None, 123, True])
def test_invalid_field_types(
    petrol_record: FuelSeriesDimensionRecord,
    field_name: str,
    invalid_value: Any,
) -> None:
    invalid = replace(
        petrol_record,
        **{field_name: invalid_value},
    )

    with pytest.raises(ValueError):
        validate_fuel_series_record(invalid)


@pytest.mark.parametrize(
    ("fuel_type", "fuel_grade", "price_basis"),
    [
        ("petrol", "93", "retail"),
        ("petrol", "95", "retail"),
        ("diesel", "50ppm", "wholesale"),
        ("diesel", "500ppm", "wholesale"),
        ("paraffin", "illuminating", "retail"),
        ("paraffin", "illuminating", "wholesale"),
        ("paraffin", "illuminating", "unverified"),
    ],
)
@pytest.mark.parametrize("region", ["inland", "coastal"])
def test_valid_classifications(
    petrol_record: FuelSeriesDimensionRecord,
    fuel_type: str,
    fuel_grade: str,
    price_basis: str,
    region: str,
) -> None:
    record = replace(
        petrol_record,
        fuel_type=fuel_type,
        fuel_grade=fuel_grade,
        price_basis=price_basis,
        region=region,
    )

    validate_fuel_series_record(record)


@pytest.mark.parametrize(
    ("fuel_type", "fuel_grade", "price_basis"),
    [
        ("petrol", "500ppm", "retail"),
        ("petrol", "95", "wholesale"),
        ("petrol", "93", "unverified"),
        ("diesel", "95", "wholesale"),
        ("diesel", "500ppm", "retail"),
        ("diesel", "50ppm", "unverified"),
        ("paraffin", "95", "unverified"),
        ("paraffin", "illuminating", "unknown"),
    ],
)
def test_invalid_classifications(
    petrol_record: FuelSeriesDimensionRecord,
    fuel_type: str,
    fuel_grade: str,
    price_basis: str,
) -> None:
    record = replace(
        petrol_record,
        fuel_type=fuel_type,
        fuel_grade=fuel_grade,
        price_basis=price_basis,
    )

    with pytest.raises(ValueError):
        validate_fuel_series_record(record)


# Complete dimension generation


def test_generate_dimension_count(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert len(records) == 7


def test_generate_dimension_series_ids(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert tuple(record.series_id for record in records) == EXPECTED_SERIES_IDS


def test_generate_dimension_unique_business_keys(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert len({record.business_key for record in records}) == 7


def test_generate_dimension_unique_classifications(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert len({record.classification_key for record in records}) == 7


def test_generation_is_deterministic() -> None:
    assert generate_fuel_series_dimension() == (generate_fuel_series_dimension())


def test_generation_is_order_independent() -> None:
    assert (
        generate_fuel_series_dimension(reversed(FUEL_SERIES))
        == generate_fuel_series_dimension()
    )


def test_generation_accepts_iterators() -> None:
    assert (
        generate_fuel_series_dimension(iter(FUEL_SERIES))
        == generate_fuel_series_dimension()
    )


def test_generate_single_series(
    petrol_definition: FuelSeries,
) -> None:
    records = generate_fuel_series_dimension([petrol_definition])

    assert len(records) == 1
    assert records[0].series_id == "petrol_95_inland"


def test_generate_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        generate_fuel_series_dimension([])


def test_generate_duplicate_definitions(
    petrol_definition: FuelSeries,
) -> None:
    with pytest.raises(ValueError, match="Duplicate fuel series ID"):
        generate_fuel_series_dimension([petrol_definition, petrol_definition])


def test_generate_future_diesel_series() -> None:
    definition = FuelSeries(
        source_column=8,
        series_id="diesel_50ppm_inland",
        fuel_type="diesel",
        fuel_grade="50ppm",
        region="inland",
        price_basis="wholesale",
    )

    record = build_fuel_series_record(definition)

    assert record.series_name == "Diesel 50ppm - Inland"
    assert record.fuel_grade == "50ppm"


# Dimension validation


def test_valid_dimension(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    validate_fuel_series_dimension(records)


def test_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_fuel_series_dimension([])


def test_duplicate_series_ids(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    with pytest.raises(ValueError, match="Duplicate fuel series ID"):
        validate_fuel_series_dimension([petrol_record, petrol_record])


def test_duplicate_classifications(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    duplicate = replace(
        petrol_record,
        series_id="another_petrol_series",
    )

    with pytest.raises(ValueError, match="Duplicate fuel classification"):
        validate_fuel_series_dimension([petrol_record, duplicate])


def test_dimension_rejects_invalid_record(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    invalid = replace(
        petrol_record,
        region="unknown",
    )

    with pytest.raises(ValueError, match="Unsupported region"):
        validate_fuel_series_dimension([invalid])


def test_dimension_validation_accepts_iterators(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    validate_fuel_series_dimension(iter(records))


# Lookup construction


def test_lookup_contains_all_series(
    lookup: dict[str, FuelSeriesDimensionRecord],
) -> None:
    assert set(lookup) == set(EXPECTED_SERIES_IDS)


def test_lookup_returns_correct_record(
    lookup: dict[str, FuelSeriesDimensionRecord],
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    assert lookup["petrol_95_inland"] == petrol_record


def test_lookup_accepts_iterators(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert build_fuel_series_lookup(iter(records)) == build_fuel_series_lookup(records)


def test_lookup_rejects_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_fuel_series_lookup([])


def test_lookup_rejects_duplicates(
    petrol_record: FuelSeriesDimensionRecord,
) -> None:
    with pytest.raises(ValueError, match="Duplicate fuel series ID"):
        build_fuel_series_lookup([petrol_record, petrol_record])


# Observation reconciliation


def test_reconcile_valid_observation(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
) -> None:
    assert (
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )
        == "petrol_95_inland"
    )


@pytest.mark.parametrize(
    "series_id",
    [None, "", 123, True],
)
def test_reconcile_invalid_series_id(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
    series_id: Any,
) -> None:
    petrol_observation["series_id"] = series_id

    with pytest.raises(ValueError, match="no series ID"):
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )


def test_reconcile_unknown_series(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
) -> None:
    petrol_observation["series_id"] = "unknown"

    with pytest.raises(ValueError, match="Unknown fuel series"):
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("fuel_type", "diesel"),
        ("fuel_grade", "93"),
        ("region", "coastal"),
        ("price_basis", "wholesale"),
    ],
)
def test_reconcile_classification_mismatch(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
    field_name: str,
    invalid_value: str,
) -> None:
    petrol_observation[field_name] = invalid_value

    with pytest.raises(
        ValueError,
        match=f"classification mismatch.*{field_name}",
    ):
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )


@pytest.mark.parametrize(
    "field_name",
    ["series_id", *CLASSIFICATION_FIELDS],
)
def test_reconcile_missing_observation_field(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
    field_name: str,
) -> None:
    del petrol_observation[field_name]

    with pytest.raises(ValueError):
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )


def test_reconcile_missing_price_observation(
    petrol_observation: dict[str, Any],
    lookup: dict[str, FuelSeriesDimensionRecord],
) -> None:
    petrol_observation["is_missing"] = True
    petrol_observation["price_zar_per_litre"] = None

    assert (
        reconcile_fuel_observation(
            petrol_observation,
            lookup,
        )
        == "petrol_95_inland"
    )


# Complete Silver reconciliation


def test_reconcile_all_series(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        observations,
        records,
    )

    assert report.total_observations == 7
    assert report.dimension_series_count == 7
    assert report.observed_series_count == 7
    assert report.missing_series == ()
    assert report.passed is True

    assert report.observations_by_series == {
        series_id: 1 for series_id in EXPECTED_SERIES_IDS
    }


def test_reconcile_full_history_shape(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        observations * 144,
        records,
    )

    assert report.total_observations == 1008
    assert report.dimension_series_count == 7
    assert report.observed_series_count == 7
    assert report.missing_series == ()
    assert report.passed is True

    assert report.observations_by_series == {
        series_id: 144 for series_id in EXPECTED_SERIES_IDS
    }


def test_reconcile_accepts_iterators(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        iter(observations),
        iter(records),
    )

    assert report.passed is True


def test_reconcile_is_order_independent(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    assert reconcile_fuel_series(
        observations,
        records,
    ) == reconcile_fuel_series(
        reversed(observations),
        reversed(records),
    )


def test_reconcile_missing_series(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        observations[:-1],
        records,
    )

    assert report.total_observations == 6
    assert report.observed_series_count == 6
    assert report.missing_series == ("petrol_95_inland",)
    assert report.passed is False


def test_reconcile_empty_observations(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series([], records)

    assert report.total_observations == 0
    assert report.observed_series_count == 0
    assert report.dimension_series_count == 7
    assert report.observations_by_series == {}
    assert report.missing_series == EXPECTED_SERIES_IDS
    assert report.passed is False


def test_reconcile_empty_dimension() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        reconcile_fuel_series([], [])


def test_reconcile_rejects_corrupted_observation(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    invalid = {
        **observations[0],
        "region": "unknown",
    }

    with pytest.raises(ValueError, match="classification mismatch"):
        reconcile_fuel_series(
            [*observations, invalid],
            records,
        )


def test_reconcile_unequal_series_counts(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        [*observations, observations[0]],
        records,
    )

    assert report.total_observations == 8
    assert report.passed is True
    assert report.observations_by_series[observations[0]["series_id"]] == 2


# Reconciliation enforcement


def test_enforce_successful_reconciliation(
    observations: list[dict[str, Any]],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        observations,
        records,
    )

    enforce_fuel_series_reconciliation(report)


def test_enforce_incomplete_reconciliation(
    petrol_observation: dict[str, Any],
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series(
        [petrol_observation],
        records,
    )

    assert len(report.missing_series) == 6

    with pytest.raises(
        ValueError,
        match="Fuel series reconciliation failed",
    ):
        enforce_fuel_series_reconciliation(report)


def test_enforce_empty_reconciliation(
    records: list[FuelSeriesDimensionRecord],
) -> None:
    report = reconcile_fuel_series([], records)

    with pytest.raises(
        ValueError,
        match="Fuel series reconciliation failed",
    ):
        enforce_fuel_series_reconciliation(report)


def test_report_rejects_inconsistent_series_counts() -> None:
    report = FuelSeriesReconciliationReport(
        total_observations=1,
        dimension_series_count=7,
        observed_series_count=1,
        observations_by_series={
            "petrol_95_inland": 1,
        },
        missing_series=(),
    )

    assert report.passed is False
