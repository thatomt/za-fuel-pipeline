from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    extract_source_headers,
    get_fuel_series,
    transform_fuel_prices,
)


def test_fuel_series_count() -> None:
    assert len(FUEL_SERIES) == 7


def test_unique_series_ids() -> None:
    identifiers = [series.series_id for series in FUEL_SERIES]

    assert len(identifiers) == len(set(identifiers))


def test_source_columns() -> None:
    columns = [series.source_column for series in FUEL_SERIES]

    assert columns == list(range(1, 8))


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        (1, "petrol_93_inland"),
        (2, "petrol_95_coastal"),
        (3, "petrol_95_inland"),
        (4, "diesel_500ppm_inland"),
        (5, "diesel_500ppm_coastal"),
        (6, "paraffin_coastal"),
        (7, "paraffin_inland"),
    ],
)
def test_get_fuel_series(
    column: int,
    expected: str,
) -> None:
    assert get_fuel_series(column).series_id == expected


@pytest.mark.parametrize("column", [-1, 0, 8, 100])
def test_invalid_source_column(column: int) -> None:
    with pytest.raises(
        ValueError,
        match="Unknown fuel-price source column",
    ):
        get_fuel_series(column)


def test_fuel_type_distribution() -> None:
    fuel_types = [series.fuel_type for series in FUEL_SERIES]

    assert fuel_types.count("petrol") == 3
    assert fuel_types.count("diesel") == 2
    assert fuel_types.count("paraffin") == 2


def test_region_distribution() -> None:
    regions = [series.region for series in FUEL_SERIES]

    assert regions.count("inland") == 4
    assert regions.count("coastal") == 3


def test_price_basis_mapping() -> None:
    for series in FUEL_SERIES:
        if series.fuel_type == "petrol":
            assert series.price_basis == "retail"

        elif series.fuel_type == "diesel":
            assert series.price_basis == "wholesale"

        elif series.fuel_type == "paraffin":
            assert series.price_basis == "unverified"


@pytest.fixture
def sample_rows() -> list[list[str | None]]:
    """Create a representative historical fuel-price table."""

    rows: list[list[str | None]] = [
        [
            "2022",
            "South African Fuel Price History",
            None,
            None,
            None,
            None,
            None,
            None,
        ],
        [
            None,
            "Petrol",
            None,
            None,
            "Diesel",
            None,
            None,
            None,
        ],
        [
            "(RSA",
            "Leaded Replacement",
            None,
            None,
            "0.05%",
            None,
            "Illuminating\nParaffin",
            None,
        ],
        [
            "c/litre)",
            "Petrol",
            None,
            "Unleaded",
            "sulphur",
            None,
            None,
            None,
        ],
        [
            None,
            "Inland",
            "Coast",
            "Inland",
            None,
            None,
            None,
            None,
        ],
        [
            None,
            None,
            None,
            None,
            "Inland",
            "Coast",
            "Coast",
            "Inland",
        ],
        [
            None,
            "93",
            "95",
            "95",
            None,
            None,
            None,
            None,
        ],
    ]

    months = [
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    ]

    for month in months:
        rows.append(
            [
                month,
                "1936.00",
                "1889.00",
                "1961.00",
                "1724.68",
                "1663.18",
                "1014.788",
                "1096.688",
            ]
        )

    rows.append(
        [
            "Ytd Avg",
            "1936.00",
            "1889.00",
            "1961.00",
            "1724.68",
            "1663.18",
            "1014.788",
            "1096.688",
        ]
    )

    return rows


@pytest.fixture
def sample_dataset(
    sample_rows: list[list[str | None]],
) -> dict[str, Any]:
    """Create a representative Bronze dataset."""

    return {
        "year": 2022,
        "dataset_id": "fuel_price_history_2022",
        "source_file": "fuel_price_history_2022.pdf",
        "source_url": "https://example.com/fuel.pdf",
        "source_sha256": "a" * 64,
        "tables": [
            {
                "page_number": 1,
                "table_number": 1,
                "rows": sample_rows,
            }
        ],
    }


def test_extract_source_headers(
    sample_rows: list[list[str | None]],
) -> None:
    headers = extract_source_headers(sample_rows)

    assert len(headers) == 7
    assert headers[1].source_product == "Leaded Replacement Petrol"
    assert headers[2].source_region == "Coast"
    assert headers[3].source_product == "Unleaded"
    assert headers[4].source_product == "Diesel 0.05% sulphur"
    assert headers[7].source_product == "Illuminating Paraffin"


def test_historical_reef_region(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[5][4] = "Reef"
    sample_rows[5][7] = "Reef"

    headers = extract_source_headers(sample_rows)

    assert headers[4].source_region == "Reef"
    assert headers[7].source_region == "Reef"


def test_combined_petrol_heading(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[2][1] = "Leaded Replacement Petrol"
    sample_rows[3][1] = None

    headers = extract_source_headers(sample_rows)

    assert headers[1].source_product == "Leaded Replacement Petrol"


def test_split_unit_heading(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[2][0] = "(RSA c/lit"
    sample_rows[3][0] = "re)"

    assert len(extract_source_headers(sample_rows)) == 7


def test_invalid_header_column_count(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[0].pop()

    with pytest.raises(ValueError, match="column count"):
        extract_source_headers(sample_rows)


def test_invalid_grade_header(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[6][1] = "91"

    with pytest.raises(ValueError, match="grade header"):
        extract_source_headers(sample_rows)


def test_invalid_price_unit(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[3][0] = "rand/litre)"

    with pytest.raises(ValueError, match="cents-per-litre"):
        extract_source_headers(sample_rows)


@pytest.mark.parametrize(
    ("row", "column", "value", "message"),
    [
        (2, 1, "Unknown", "petrol product heading"),
        (3, 3, "Unknown", "unleaded petrol heading"),
        (2, 4, "0.005%", "diesel product heading"),
        (2, 6, "Unknown", "paraffin product heading"),
        (4, 1, "Unknown", "Expected one region"),
        (4, 1, "Coast", "Region mismatch"),
    ],
)
def test_invalid_source_headers(
    sample_rows: list[list[str | None]],
    row: int,
    column: int,
    value: str,
    message: str,
) -> None:
    sample_rows[row][column] = value

    with pytest.raises(ValueError, match=message):
        extract_source_headers(sample_rows)


def test_duplicate_region_heading(
    sample_rows: list[list[str | None]],
) -> None:
    sample_rows[5][1] = "Inland"

    with pytest.raises(ValueError, match="Expected one region"):
        extract_source_headers(sample_rows)


def test_transform_record_count(
    sample_dataset: dict[str, Any],
) -> None:
    records = transform_fuel_prices(sample_dataset)

    assert len(records) == 84
    assert all(not record.is_missing for record in records)


def test_transformed_record_values(
    sample_dataset: dict[str, Any],
) -> None:
    record = transform_fuel_prices(sample_dataset)[0]

    assert record.price_date == date(2022, 1, 1)
    assert record.year == 2022
    assert record.month == 1
    assert record.series_id == "petrol_93_inland"
    assert record.fuel_type == "petrol"
    assert record.fuel_grade == "93"
    assert record.region == "inland"
    assert record.source_region == "Inland"
    assert record.raw_price == "1936.00"
    assert record.price_cents_per_litre == Decimal("1936.00")
    assert record.price_zar_per_litre == Decimal("19.36")
    assert record.is_missing is False


def test_transformed_source_lineage(
    sample_dataset: dict[str, Any],
) -> None:
    record = transform_fuel_prices(sample_dataset)[0]

    assert record.source_dataset_id == "fuel_price_history_2022"
    assert record.source_file == "fuel_price_history_2022.pdf"
    assert record.source_url == "https://example.com/fuel.pdf"
    assert record.source_sha256 == "a" * 64
    assert record.source_page == 1
    assert record.source_table == 1
    assert record.source_rows == (7,)
    assert record.source_column == 1


def test_transformed_unique_keys(
    sample_dataset: dict[str, Any],
) -> None:
    records = transform_fuel_prices(sample_dataset)

    keys = {(record.price_date, record.series_id) for record in records}

    assert len(keys) == len(records)


def test_transformed_date_range(
    sample_dataset: dict[str, Any],
) -> None:
    records = transform_fuel_prices(sample_dataset)

    assert records[0].price_date == date(2022, 1, 1)
    assert records[-1].price_date == date(2022, 12, 1)


def test_transformed_missing_prices(
    sample_dataset: dict[str, Any],
) -> None:
    rows = sample_dataset["tables"][0]["rows"]
    rows[18] = ["Dec", None, None, None, None, None, None, None]

    records = transform_fuel_prices(sample_dataset)
    missing = [record for record in records if record.is_missing]

    assert len(records) == 84
    assert len(missing) == 7

    for record in missing:
        assert record.price_date == date(2022, 12, 1)
        assert record.raw_price is None
        assert record.price_cents_per_litre is None
        assert record.price_zar_per_litre is None


def test_transformed_decimal_comma(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"][0]["rows"][7][1] = "2295,00"

    record = transform_fuel_prices(sample_dataset)[0]

    assert record.raw_price == "2295,00"
    assert record.price_zar_per_litre == Decimal("22.95")


def test_transformed_decimal_precision(
    sample_dataset: dict[str, Any],
) -> None:
    records = transform_fuel_prices(sample_dataset)

    assert records[5].price_zar_per_litre == Decimal("10.14788")


def test_transformed_raw_whitespace(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"][0]["rows"][7][1] = " 1936.00 "

    record = transform_fuel_prices(sample_dataset)[0]

    assert record.raw_price == " 1936.00 "
    assert record.price_zar_per_litre == Decimal("19.36")


def test_transformed_fragmented_lineage(
    sample_dataset: dict[str, Any],
) -> None:
    rows = sample_dataset["tables"][0]["rows"]

    january = rows[7]

    rows[7:8] = [
        [None, *january[1:]],
        ["Jan", None, None, None, None, None, None, None],
    ]

    records = transform_fuel_prices(sample_dataset)

    assert len(records) == 84
    assert records[0].source_rows == (7,)
    assert records[0].price_date == date(2022, 1, 1)


def test_transformed_historical_region(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"][0]["rows"][5][4] = "Reef"

    records = transform_fuel_prices(sample_dataset)

    assert records[3].source_region == "Reef"
    assert records[3].region == "inland"


def test_transform_invalid_price(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"][0]["rows"][7][1] = "invalid"

    with pytest.raises(ValueError, match="Invalid fuel price"):
        transform_fuel_prices(sample_dataset)


@pytest.mark.parametrize("year", ["2022", None, True])
def test_transform_invalid_year(
    sample_dataset: dict[str, Any],
    year: Any,
) -> None:
    sample_dataset["year"] = year

    with pytest.raises(ValueError, match="year must be an integer"):
        transform_fuel_prices(sample_dataset)


def test_transform_empty_tables(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"] = []

    with pytest.raises(ValueError, match="No fuel-price tables"):
        transform_fuel_prices(sample_dataset)


def test_transform_multiple_tables(
    sample_dataset: dict[str, Any],
) -> None:
    sample_dataset["tables"].append(sample_dataset["tables"][0])

    with pytest.raises(ValueError, match="exactly one"):
        transform_fuel_prices(sample_dataset)
