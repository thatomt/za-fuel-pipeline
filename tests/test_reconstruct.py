"""Unit tests for monthly fuel-price row reconstruction."""

import pytest

from za_fuel_pipeline.transform.reconstruct import (
    MonthlyRow,
    can_merge,
    clean_cell,
    find_data_rows,
    merge_fragment,
    reconstruct_rows,
)

RawRow = list[str | None]

MONTH_LABELS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "July",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]

SAMPLE_PRICES = [
    "1936.00",
    "1889.00",
    "1961.00",
    "1724.68",
    "1663.18",
    "1014.788",
    "1096.688",
]


def make_table() -> list[RawRow]:
    """Create a fresh sample annual fuel-price table."""

    rows: list[RawRow] = [
        ["2022", None, None, None, None, None, None, None],
        [None, "93", "95", "95", None, None, None, None],
    ]

    for month in MONTH_LABELS:
        rows.append([month, *SAMPLE_PRICES])

    rows.append(["Ytd Avg", *SAMPLE_PRICES])

    return rows


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        (" ", None),
        (" 1936.00 ", "1936.00"),
        ("2295,00", "2295,00"),
        ("1 699.288", "1 699.288"),
    ],
)
def test_clean_cell(
    value: str | None,
    expected: str | None,
) -> None:
    assert clean_cell(value) == expected


def test_find_data_rows() -> None:
    rows = find_data_rows(make_table())

    assert len(rows) == 12
    assert rows[0][1][0] == "Jan"
    assert rows[-1][1][0] == "Dec"


def test_complete_monthly_rows() -> None:
    records = reconstruct_rows(make_table())

    assert len(records) == 12
    assert [record.month for record in records] == list(range(1, 13))

    for record in records:
        assert record.prices == SAMPLE_PRICES


def test_fragment_before_month_label() -> None:
    rows = make_table()

    rows[2] = ["Jan", *([None] * 7)]
    rows.insert(2, [None, *SAMPLE_PRICES])

    records = reconstruct_rows(rows)

    assert records[0].prices == SAMPLE_PRICES
    assert records[0].source_rows == [2, 3]


def test_fragment_after_month_label() -> None:
    rows = make_table()

    rows[2] = ["Jan", *([None] * 7)]
    rows.insert(3, [None, *SAMPLE_PRICES])

    records = reconstruct_rows(rows)

    assert records[0].prices == SAMPLE_PRICES
    assert records[0].source_rows == [2, 3]


def test_partial_monthly_fragment() -> None:
    rows = make_table()

    rows[2] = [
        "Jan",
        None,
        None,
        None,
        *SAMPLE_PRICES[3:],
    ]

    rows.insert(
        2,
        [None, *SAMPLE_PRICES[:3], *([None] * 4)],
    )

    records = reconstruct_rows(rows)

    assert records[0].prices == SAMPLE_PRICES
    assert records[0].source_rows == [2, 3]


def test_fragments_on_both_sides() -> None:
    """Reproduce the September 2022 extraction pattern."""

    rows = make_table()

    rows[10] = ["Sep", *([None] * 7)]

    rows.insert(
        10,
        [
            None,
            "2295,00",
            "2273.00",
            "2338.00",
            "2396.10",
            None,
            "1681,088",
            "1760,288",
        ],
    )

    rows.insert(
        12,
        [None, None, None, None, None, "2330.90", None, None],
    )

    records = reconstruct_rows(rows)

    september = records[8]

    assert september.prices == [
        "2295,00",
        "2273.00",
        "2338.00",
        "2396.10",
        "2330.90",
        "1681,088",
        "1760,288",
    ]

    assert september.source_rows == [10, 11, 12]


def test_missing_december_prices() -> None:
    rows = make_table()

    rows[13] = ["Dec", *([None] * 7)]

    records = reconstruct_rows(rows)

    assert len(records) == 12
    assert records[-1].month == 12
    assert records[-1].prices == [None] * 7


def test_blank_rows_are_ignored() -> None:
    rows = make_table()

    rows.insert(3, ["", "", "", "", "", "", "", ""])
    rows.insert(5, [None] * 8)

    records = reconstruct_rows(rows)

    assert len(records) == 12
    assert all(record.prices == SAMPLE_PRICES for record in records)


@pytest.mark.parametrize("footer", ["Ytd", "Avg", "Ytd Avg"])
def test_summary_rows_are_excluded(footer: str) -> None:
    rows = make_table()

    rows[-1] = [footer, *SAMPLE_PRICES]
    rows.append([None, *SAMPLE_PRICES])

    records = reconstruct_rows(rows)

    assert len(records) == 12
    assert sum(price is not None for record in records for price in record.prices) == 84


def test_invalid_column_count() -> None:
    rows = make_table()
    rows[2] = ["Jan", "1936.00"]

    with pytest.raises(ValueError, match="Unexpected column count"):
        reconstruct_rows(rows)


def test_missing_header() -> None:
    rows = make_table()
    del rows[1]

    with pytest.raises(ValueError, match="header not found"):
        reconstruct_rows(rows)


def test_empty_table() -> None:
    with pytest.raises(ValueError, match="header not found"):
        reconstruct_rows([])


def test_no_monthly_data() -> None:
    rows: list[RawRow] = [
        [None, "93", "95", "95", None, None, None, None],
        ["Ytd Avg", *([None] * 7)],
    ]

    with pytest.raises(ValueError, match="No monthly data rows"):
        reconstruct_rows(rows)


def test_duplicate_month() -> None:
    rows = make_table()
    rows.insert(3, ["Jan", *SAMPLE_PRICES])

    with pytest.raises(ValueError, match="Duplicate month"):
        reconstruct_rows(rows)


def test_missing_month() -> None:
    rows = make_table()
    del rows[5]

    with pytest.raises(ValueError, match="chronological order"):
        reconstruct_rows(rows)


def test_months_out_of_order() -> None:
    rows = make_table()
    rows[2], rows[3] = rows[3], rows[2]

    with pytest.raises(ValueError, match="chronological order"):
        reconstruct_rows(rows)


def test_unexpected_row_label() -> None:
    rows = make_table()
    rows.insert(3, ["Unknown", *SAMPLE_PRICES])

    with pytest.raises(ValueError, match="Unexpected row label"):
        reconstruct_rows(rows)


def test_ambiguous_fragment() -> None:
    rows = make_table()

    rows[2] = ["Jan", *([None] * 7)]
    rows[3] = ["Feb", *([None] * 7)]

    rows.insert(3, [None, *SAMPLE_PRICES])

    with pytest.raises(ValueError, match="Cannot uniquely assign"):
        reconstruct_rows(rows)


def test_unassignable_fragment() -> None:
    rows = make_table()
    rows.insert(3, [None, *SAMPLE_PRICES])

    with pytest.raises(ValueError, match="Cannot uniquely assign"):
        reconstruct_rows(rows)


def test_merge_conflicting_price() -> None:
    record = MonthlyRow(
        month=1,
        prices=list(SAMPLE_PRICES),
        source_rows=[2],
    )

    with pytest.raises(ValueError, match="Conflicting price"):
        merge_fragment(
            record,
            ["2000.00", *([None] * 6)],
            3,
        )

    assert record.prices == SAMPLE_PRICES
    assert record.source_rows == [2]


def test_merge_invalid_price_count() -> None:
    record = MonthlyRow(
        month=1,
        prices=[None] * 7,
        source_rows=[2],
    )

    with pytest.raises(ValueError, match="Invalid number"):
        merge_fragment(record, ["1936.00"], 3)


def test_can_merge_complementary_prices() -> None:
    record = MonthlyRow(
        month=1,
        prices=[None] * 7,
        source_rows=[2],
    )

    assert can_merge(record, SAMPLE_PRICES)


def test_cannot_merge_overlapping_prices() -> None:
    record = MonthlyRow(
        month=1,
        prices=list(SAMPLE_PRICES),
        source_rows=[2],
    )

    assert not can_merge(record, SAMPLE_PRICES)
