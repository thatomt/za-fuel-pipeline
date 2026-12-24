import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from za_fuel_pipeline.extract.source_registry import DatasetSource
from za_fuel_pipeline.transform.fuel_prices import FuelPriceRecord
from za_fuel_pipeline.validation.monthly_coverage import (
    get_expected_record_keys,
    load_allowed_missing_months,
    validate_monthly_coverage,
)


@pytest.fixture
def sources() -> list[DatasetSource]:
    return [
        DatasetSource(
            id="fuel_price_history_2022",
            year=2022,
            url="https://example.com/fuel.pdf",
            filename="fuel_price_history_2022.pdf",
            format="pdf",
        )
    ]


@pytest.fixture
def annual_records(
    valid_records: list[FuelPriceRecord],
) -> list[FuelPriceRecord]:
    january_records = [record for record in valid_records if record.month == 1]

    return [
        replace(
            record,
            price_date=date(2022, month, 1),
            month=month,
        )
        for month in range(1, 13)
        for record in january_records
    ]


@pytest.fixture
def coverage_config(tmp_path: Path) -> Path:
    path = tmp_path / "fuel_coverage.json"

    path.write_text(
        json.dumps(
            {
                "dataset": "fuel_prices",
                "schema_version": "1.0",
                "allowed_missing_months": [
                    {
                        "year": 2022,
                        "month": 12,
                        "reason": "November historical report.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    return path


def test_load_allowed_missing_months(
    coverage_config: Path,
) -> None:
    assert load_allowed_missing_months(coverage_config) == {date(2022, 12, 1)}


def test_empty_allowed_missing_months(
    coverage_config: Path,
) -> None:
    data = json.loads(coverage_config.read_text(encoding="utf-8"))

    data["allowed_missing_months"] = []

    coverage_config.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    assert load_allowed_missing_months(coverage_config) == set()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("dataset", "inflation", "Invalid coverage"),
        ("schema_version", "2.0", "Unsupported"),
        ("allowed_missing_months", None, "must be a list"),
    ],
)
def test_invalid_configuration(
    coverage_config: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    data = json.loads(coverage_config.read_text(encoding="utf-8"))

    data[field] = value

    coverage_config.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=message):
        load_allowed_missing_months(coverage_config)


def test_configuration_not_object(
    coverage_config: Path,
) -> None:
    coverage_config.write_text("[]", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="Expected a coverage configuration object",
    ):
        load_allowed_missing_months(coverage_config)


@pytest.mark.parametrize(
    "entry",
    [
        None,
        "2022-12",
        {"year": "2022", "month": 12, "reason": "Test"},
        {"year": 2022, "month": True, "reason": "Test"},
        {"year": 2022, "month": 13, "reason": "Test"},
        {"year": 2022, "month": 0, "reason": "Test"},
        {"year": 2022, "month": 12, "reason": ""},
        {"year": 2022, "month": 12, "reason": "   "},
        {"year": 2022, "month": 12},
    ],
)
def test_invalid_missing_month_entry(
    coverage_config: Path,
    entry: object,
) -> None:
    data = json.loads(coverage_config.read_text(encoding="utf-8"))

    data["allowed_missing_months"] = [entry]

    coverage_config.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_allowed_missing_months(coverage_config)


def test_duplicate_allowed_missing_month(
    coverage_config: Path,
) -> None:
    data = json.loads(coverage_config.read_text(encoding="utf-8"))

    data["allowed_missing_months"] *= 2

    coverage_config.write_text(
        json.dumps(data),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Duplicate allowed missing month",
    ):
        load_allowed_missing_months(coverage_config)


def test_expected_annual_record_keys(
    sources: list[DatasetSource],
) -> None:
    keys = get_expected_record_keys(sources)

    assert len(keys) == 84
    assert (date(2022, 1, 1), "petrol_93_inland") in keys
    assert (date(2022, 12, 1), "paraffin_inland") in keys


def test_multiple_registered_years(
    sources: list[DatasetSource],
) -> None:
    sources.append(
        replace(
            sources[0],
            id="fuel_price_history_2023",
            year=2023,
            filename="fuel_price_history_2023.pdf",
        )
    )

    assert len(get_expected_record_keys(sources)) == 168


def test_no_registered_years() -> None:
    with pytest.raises(
        ValueError,
        match="No registered source years",
    ):
        get_expected_record_keys([])


def test_duplicate_registered_years(
    sources: list[DatasetSource],
) -> None:
    with pytest.raises(
        ValueError,
        match="Duplicate registered source years",
    ):
        get_expected_record_keys(sources * 2)


def test_complete_annual_coverage(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    assert len(annual_records) == 84

    validate_monthly_coverage(
        annual_records,
        sources,
        set(),
    )


def test_allowed_missing_prices(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    records = [
        replace(
            record,
            raw_price=None,
            price_cents_per_litre=None,
            price_zar_per_litre=None,
            is_missing=True,
        )
        if record.month == 12
        else record
        for record in annual_records
    ]

    validate_monthly_coverage(
        records,
        sources,
        {date(2022, 12, 1)},
    )


def test_recovered_missing_prices(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    validate_monthly_coverage(
        annual_records,
        sources,
        {date(2022, 12, 1)},
    )


def test_unexpected_missing_price(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    annual_records[0] = replace(
        annual_records[0],
        raw_price=None,
        price_cents_per_litre=None,
        price_zar_per_litre=None,
        is_missing=True,
    )

    with pytest.raises(
        ValueError,
        match="Unexpected missing prices",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            set(),
        )


@pytest.mark.parametrize(
    "field",
    ["price_cents_per_litre", "price_zar_per_litre"],
)
def test_unexpected_null_price(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
    field: str,
) -> None:
    record = annual_records[0]

    if field == "price_cents_per_litre":
        annual_records[0] = replace(
            record,
            price_cents_per_litre=None,
        )
    else:
        annual_records[0] = replace(
            record,
            price_zar_per_litre=None,
        )

    with pytest.raises(
        ValueError,
        match="Unexpected missing prices",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            set(),
        )


def test_missing_record_key(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    with pytest.raises(
        ValueError,
        match="Missing expected record keys",
    ):
        validate_monthly_coverage(
            annual_records[1:],
            sources,
            set(),
        )


def test_missing_record_in_allowed_month(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    with pytest.raises(
        ValueError,
        match="Missing expected record keys",
    ):
        validate_monthly_coverage(
            annual_records[:-1],
            sources,
            {date(2022, 12, 1)},
        )


def test_duplicate_record_key(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    annual_records.append(annual_records[0])

    with pytest.raises(
        ValueError,
        match="Duplicate record keys",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            set(),
        )


def test_unexpected_year(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    annual_records.append(
        replace(
            annual_records[0],
            price_date=date(2023, 1, 1),
            year=2023,
        )
    )

    with pytest.raises(
        ValueError,
        match="Unexpected record keys",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            set(),
        )


def test_unexpected_fuel_series(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    annual_records.append(
        replace(
            annual_records[0],
            series_id="unknown_fuel_series",
        )
    )

    with pytest.raises(
        ValueError,
        match="Unexpected record keys",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            set(),
        )


def test_exception_outside_registered_coverage(
    annual_records: list[FuelPriceRecord],
    sources: list[DatasetSource],
) -> None:
    with pytest.raises(
        ValueError,
        match="Allowed missing months outside registered coverage",
    ):
        validate_monthly_coverage(
            annual_records,
            sources,
            {date(2023, 12, 1)},
        )


def test_empty_records(
    sources: list[DatasetSource],
) -> None:
    with pytest.raises(
        ValueError,
        match="Missing expected record keys",
    ):
        validate_monthly_coverage(
            [],
            sources,
            set(),
        )
