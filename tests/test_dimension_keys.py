from datetime import date, datetime
from typing import Any

import pytest

from za_fuel_pipeline.database.dimension_keys import (
    MAX_BIGINT,
    MAX_INTEGER,
    DimensionKeyLookup,
    build_date_key_lookup,
    build_dimension_key_lookup,
    build_series_key_lookup,
    build_source_key_lookup,
    validate_business_key,
    validate_surrogate_key,
)

CHECKSUM = "a" * 64
SECOND_CHECKSUM = "b" * 64


@pytest.fixture
def date_rows() -> list[dict[str, Any]]:
    return [
        {
            "calendar_date": date(2020, 5, 1),
            "date_key": 202005,
        },
        {
            "calendar_date": date(2020, 6, 1),
            "date_key": 202006,
        },
    ]


@pytest.fixture
def series_rows() -> list[dict[str, Any]]:
    return [
        {
            "series_id": "petrol_93_inland",
            "fuel_series_key": 101,
        },
        {
            "series_id": "petrol_95_inland",
            "fuel_series_key": 102,
        },
    ]


@pytest.fixture
def source_rows() -> list[dict[str, Any]]:
    return [
        {
            "dataset_id": "fuel_price_history_2020",
            "source_sha256": CHECKSUM,
            "source_key": 1001,
        },
        {
            "dataset_id": "fuel_price_history_2020",
            "source_sha256": SECOND_CHECKSUM,
            "source_key": 1002,
        },
    ]


@pytest.fixture
def lookup(
    date_rows: list[dict[str, Any]],
    series_rows: list[dict[str, Any]],
    source_rows: list[dict[str, Any]],
) -> DimensionKeyLookup:
    return build_dimension_key_lookup(
        date_rows,
        series_rows,
        source_rows,
        "fuel_series_key",
    )


# Surrogate key validation


@pytest.mark.parametrize("value", [1, 101, 1001, MAX_INTEGER])
def test_valid_surrogate_keys(value: int) -> None:
    assert validate_surrogate_key(value, "key") == value


@pytest.mark.parametrize(
    "value",
    [None, True, False, 1.0, "1", [], {}],
)
def test_invalid_surrogate_key_types(value: Any) -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        validate_surrogate_key(value, "key")


@pytest.mark.parametrize(
    "value",
    [0, -1, -100, MAX_INTEGER + 1],
)
def test_invalid_surrogate_key_ranges(value: int) -> None:
    with pytest.raises(ValueError, match="outside"):
        validate_surrogate_key(value, "key")


def test_bigint_boundary() -> None:
    assert (
        validate_surrogate_key(
            MAX_BIGINT,
            "source_key",
            MAX_BIGINT,
        )
        == MAX_BIGINT
    )


def test_bigint_overflow() -> None:
    with pytest.raises(ValueError, match="outside"):
        validate_surrogate_key(
            MAX_BIGINT + 1,
            "source_key",
            MAX_BIGINT,
        )


# Business key validation


@pytest.mark.parametrize(
    "value",
    ["petrol_93_inland", "headline_cpi", "CPS00000"],
)
def test_valid_business_keys(value: str) -> None:
    assert validate_business_key(value, "key") == value


@pytest.mark.parametrize(
    "value",
    [None, 123, True, "", " ", "\t", [], {}],
)
def test_empty_or_invalid_business_keys(value: Any) -> None:
    with pytest.raises(ValueError, match="nonempty text"):
        validate_business_key(value, "key")


@pytest.mark.parametrize(
    "value",
    [" key", "key ", "key\x00", "\tkey", "key\n"],
)
def test_malformed_business_keys(value: str) -> None:
    with pytest.raises(ValueError, match="Invalid business key"):
        validate_business_key(value, "key")


# Date dimension lookup


def test_build_date_lookup(
    date_rows: list[dict[str, Any]],
) -> None:
    assert build_date_key_lookup(date_rows) == {
        date(2020, 5, 1): 202005,
        date(2020, 6, 1): 202006,
    }


def test_empty_date_lookup() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_date_key_lookup([])


@pytest.mark.parametrize(
    "value",
    [None, "2020-05-01", 202005, datetime(2020, 5, 1)],
)
def test_invalid_calendar_date(value: Any) -> None:
    with pytest.raises(ValueError, match="calendar date"):
        build_date_key_lookup(
            [
                {
                    "calendar_date": value,
                    "date_key": 202005,
                }
            ]
        )


@pytest.mark.parametrize(
    "value",
    [date(2020, 5, 2), date(1899, 1, 1), date(2101, 1, 1)],
)
def test_invalid_calendar_period(value: date) -> None:
    with pytest.raises(ValueError):
        build_date_key_lookup(
            [
                {
                    "calendar_date": value,
                    "date_key": 202005,
                }
            ]
        )


def test_date_key_mismatch() -> None:
    with pytest.raises(ValueError, match="Date key mismatch"):
        build_date_key_lookup(
            [
                {
                    "calendar_date": date(2020, 5, 1),
                    "date_key": 202006,
                }
            ]
        )


def test_duplicate_calendar_date(
    date_rows: list[dict[str, Any]],
) -> None:
    with pytest.raises(ValueError, match="Duplicate calendar date"):
        build_date_key_lookup([*date_rows, date_rows[0]])


def test_date_lookup_accepts_iterator(
    date_rows: list[dict[str, Any]],
) -> None:
    assert build_date_key_lookup(iter(date_rows)) == build_date_key_lookup(date_rows)


# Series dimension lookup


def test_build_fuel_series_lookup(
    series_rows: list[dict[str, Any]],
) -> None:
    assert build_series_key_lookup(
        series_rows,
        "fuel_series_key",
    ) == {
        "petrol_93_inland": 101,
        "petrol_95_inland": 102,
    }


def test_build_cpi_series_lookup() -> None:
    assert build_series_key_lookup(
        [
            {
                "series_id": "headline_cpi",
                "cpi_series_key": 301,
            }
        ],
        "cpi_series_key",
    ) == {"headline_cpi": 301}


@pytest.mark.parametrize(
    "column",
    ["series_key", "source_key", "date_key", ""],
)
def test_unsupported_series_key_column(column: str) -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        build_series_key_lookup([], column)


def test_empty_series_lookup() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_series_key_lookup([], "fuel_series_key")


def test_duplicate_series_id(
    series_rows: list[dict[str, Any]],
) -> None:
    with pytest.raises(ValueError, match="Duplicate series ID"):
        build_series_key_lookup(
            [*series_rows, series_rows[0]],
            "fuel_series_key",
        )


def test_duplicate_series_surrogate_key(
    series_rows: list[dict[str, Any]],
) -> None:
    series_rows[1]["fuel_series_key"] = 101

    with pytest.raises(ValueError, match="Duplicate series key"):
        build_series_key_lookup(
            series_rows,
            "fuel_series_key",
        )


@pytest.mark.parametrize("value", [None, True, 0, -1, "101"])
def test_invalid_series_surrogate_key(value: Any) -> None:
    with pytest.raises(ValueError):
        build_series_key_lookup(
            [
                {
                    "series_id": "petrol_93_inland",
                    "fuel_series_key": value,
                }
            ],
            "fuel_series_key",
        )


# Versioned source dimension lookup


def test_source_version_lookup(
    source_rows: list[dict[str, Any]],
) -> None:
    assert build_source_key_lookup(source_rows) == {
        ("fuel_price_history_2020", CHECKSUM): 1001,
        ("fuel_price_history_2020", SECOND_CHECKSUM): 1002,
    }


def test_empty_source_lookup() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_source_key_lookup([])


@pytest.mark.parametrize(
    "checksum",
    [
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        "z" * 64,
    ],
)
def test_invalid_source_checksum(checksum: str) -> None:
    with pytest.raises(ValueError, match="Invalid source checksum"):
        build_source_key_lookup(
            [
                {
                    "dataset_id": "fuel_price_history_2020",
                    "source_sha256": checksum,
                    "source_key": 1001,
                }
            ]
        )


def test_duplicate_source_business_key(
    source_rows: list[dict[str, Any]],
) -> None:
    with pytest.raises(ValueError, match="Duplicate source business key"):
        build_source_key_lookup([*source_rows, source_rows[0]])


def test_duplicate_source_surrogate_key(
    source_rows: list[dict[str, Any]],
) -> None:
    source_rows[1]["source_key"] = 1001

    with pytest.raises(ValueError, match="Duplicate source key"):
        build_source_key_lookup(source_rows)


def test_source_lookup_supports_bigint(
    source_rows: list[dict[str, Any]],
) -> None:
    source_rows[0]["source_key"] = MAX_BIGINT

    result = build_source_key_lookup(source_rows)

    assert result[("fuel_price_history_2020", CHECKSUM)] == MAX_BIGINT


def test_same_checksum_different_datasets(
    source_rows: list[dict[str, Any]],
) -> None:
    source_rows[1]["dataset_id"] = "alternative_dataset"
    source_rows[1]["source_sha256"] = CHECKSUM

    result = build_source_key_lookup(source_rows)

    assert len(result) == 2


# Combined dimension lookup


def test_resolve_date_key(
    lookup: DimensionKeyLookup,
) -> None:
    assert lookup.resolve_date_key(date(2020, 5, 1)) == 202005


def test_resolve_series_key(
    lookup: DimensionKeyLookup,
) -> None:
    assert lookup.resolve_series_key("petrol_93_inland") == 101


def test_resolve_source_key(
    lookup: DimensionKeyLookup,
) -> None:
    assert (
        lookup.resolve_source_key(
            "fuel_price_history_2020",
            CHECKSUM,
        )
        == 1001
    )


def test_resolve_second_source_version(
    lookup: DimensionKeyLookup,
) -> None:
    assert (
        lookup.resolve_source_key(
            "fuel_price_history_2020",
            SECOND_CHECKSUM,
        )
        == 1002
    )


def test_unknown_date(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="Unknown dimension date"):
        lookup.resolve_date_key(date(2025, 1, 1))


def test_unknown_series(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="Unknown dimension series"):
        lookup.resolve_series_key("unknown_series")


def test_unknown_source_version(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="Unknown source version"):
        lookup.resolve_source_key(
            "fuel_price_history_2020",
            "c" * 64,
        )


def test_unknown_source_dataset(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(ValueError, match="Unknown source version"):
        lookup.resolve_source_key(
            "unknown_dataset",
            CHECKSUM,
        )


def test_date_lookup_is_read_only(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(TypeError):
        lookup.date_keys[date(2020, 5, 1)] = 999  # type: ignore[index]


def test_series_lookup_is_read_only(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(TypeError):
        lookup.series_keys["petrol_93_inland"] = 999  # type: ignore[index]


def test_source_lookup_is_read_only(
    lookup: DimensionKeyLookup,
) -> None:
    with pytest.raises(TypeError):
        lookup.source_keys[("fuel_price_history_2020", CHECKSUM)] = 999  # type: ignore[index]


def test_lookup_independent_of_input_rows(
    date_rows: list[dict[str, Any]],
    series_rows: list[dict[str, Any]],
    source_rows: list[dict[str, Any]],
) -> None:
    lookup = build_dimension_key_lookup(
        date_rows,
        series_rows,
        source_rows,
        "fuel_series_key",
    )

    date_rows.clear()
    series_rows.clear()
    source_rows.clear()

    assert len(lookup.date_keys) == 2
    assert len(lookup.series_keys) == 2
    assert len(lookup.source_keys) == 2
