from datetime import date
from decimal import Decimal

import pytest

from za_fuel_pipeline.transform.fuel_prices import (
    FUEL_SERIES,
    FuelPriceRecord,
)


@pytest.fixture
def valid_records() -> list[FuelPriceRecord]:
    """Create two complete months of valid fuel prices."""

    records: list[FuelPriceRecord] = []

    for month in (1, 2):
        for series in FUEL_SERIES:
            price = Decimal("15.00") if series.region == "inland" else Decimal("14.00")

            cents = price * Decimal("100")

            records.append(
                FuelPriceRecord(
                    price_date=date(2022, month, 1),
                    year=2022,
                    month=month,
                    series_id=series.series_id,
                    fuel_type=series.fuel_type,
                    fuel_grade=series.fuel_grade,
                    region=series.region,
                    source_region=("Inland" if series.region == "inland" else "Coast"),
                    source_product=series.fuel_type,
                    price_basis=series.price_basis,
                    raw_price=str(cents),
                    price_cents_per_litre=cents,
                    price_zar_per_litre=price,
                    is_missing=False,
                    source_dataset_id="fuel_price_history_2022",
                    source_file="fuel_price_history_2022.pdf",
                    source_url="https://example.com/fuel.pdf",
                    source_sha256="a" * 64,
                    source_page=1,
                    source_table=1,
                    source_rows=(month + 10,),
                    source_column=series.source_column,
                )
            )

    return records


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register optional integration test execution."""

    parser.addoption(
        "--run-integration",
        action="store_true",
        default=False,
        help="Run tests requiring external infrastructure.",
    )


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """Skip integration tests unless explicitly enabled."""

    if config.getoption("--run-integration"):
        return

    skip_integration = pytest.mark.skip(reason="Requires --run-integration option.")

    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_integration)
