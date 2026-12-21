"""Define and transform historical fuel-price series."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from za_fuel_pipeline.transform.normalise import (
    cents_to_zar,
    create_price_date,
    normalise_price,
    normalise_region,
)
from za_fuel_pipeline.transform.reconstruct import reconstruct_rows


@dataclass(frozen=True)
class FuelSeries:
    """Describe a fuel-price series in a historical source table."""

    source_column: int
    series_id: str
    fuel_type: str
    fuel_grade: str
    region: str
    price_basis: str


FUEL_SERIES: tuple[FuelSeries, ...] = (
    FuelSeries(
        source_column=1,
        series_id="petrol_93_inland",
        fuel_type="petrol",
        fuel_grade="93",
        region="inland",
        price_basis="retail",
    ),
    FuelSeries(
        source_column=2,
        series_id="petrol_95_coastal",
        fuel_type="petrol",
        fuel_grade="95",
        region="coastal",
        price_basis="retail",
    ),
    FuelSeries(
        source_column=3,
        series_id="petrol_95_inland",
        fuel_type="petrol",
        fuel_grade="95",
        region="inland",
        price_basis="retail",
    ),
    FuelSeries(
        source_column=4,
        series_id="diesel_500ppm_inland",
        fuel_type="diesel",
        fuel_grade="500ppm",
        region="inland",
        price_basis="wholesale",
    ),
    FuelSeries(
        source_column=5,
        series_id="diesel_500ppm_coastal",
        fuel_type="diesel",
        fuel_grade="500ppm",
        region="coastal",
        price_basis="wholesale",
    ),
    FuelSeries(
        source_column=6,
        series_id="paraffin_coastal",
        fuel_type="paraffin",
        fuel_grade="illuminating",
        region="coastal",
        price_basis="unverified",
    ),
    FuelSeries(
        source_column=7,
        series_id="paraffin_inland",
        fuel_type="paraffin",
        fuel_grade="illuminating",
        region="inland",
        price_basis="unverified",
    ),
)


def get_fuel_series(source_column: int) -> FuelSeries:
    """Return the fuel series associated with a source column."""

    for series in FUEL_SERIES:
        if series.source_column == source_column:
            return series

    raise ValueError(f"Unknown fuel-price source column: {source_column}")


@dataclass(frozen=True)
class FuelPriceRecord:
    """Represent a normalised monthly fuel-price observation."""

    price_date: date
    year: int
    month: int

    series_id: str
    fuel_type: str
    fuel_grade: str
    region: str

    source_region: str
    source_product: str
    price_basis: str

    raw_price: str | None
    price_cents_per_litre: Decimal | None
    price_zar_per_litre: Decimal | None
    is_missing: bool

    source_dataset_id: str
    source_file: str
    source_url: str
    source_sha256: str

    source_page: int
    source_table: int
    source_rows: tuple[int, ...]
    source_column: int


@dataclass(frozen=True)
class SourceHeader:
    """Describe the original labels of a fuel-price column."""

    source_column: int
    source_product: str
    source_region: str


def extract_source_headers(
    rows: list[list[str | None]],
) -> dict[int, SourceHeader]:
    """Extract and validate the historical fuel-price headers."""

    header_rows: list[list[str]] = []
    grade_header_found = False

    for index, row in enumerate(rows):
        if len(row) != 8:
            raise ValueError(f"Unexpected header column count at row {index}")

        cleaned = [" ".join(value.split()) if value else "" for value in row]

        header_rows.append(cleaned)

        if cleaned[1:4] == ["93", "95", "95"]:
            grade_header_found = True
            break

    if not grade_header_found:
        raise ValueError("Expected petrol grade header not found.")

    # Combine fragmented header text within each column.
    column_text = {
        column: " ".join(row[column] for row in header_rows if row[column])
        for column in range(8)
    }

    # Validate the published unit, including split header text.
    unit_text = "".join(column_text[0].casefold().split())

    if "c/litre" not in unit_text:
        raise ValueError("Expected cents-per-litre unit not found.")

    # Validate product headings.
    if "Leaded Replacement Petrol" not in column_text[1]:
        raise ValueError("Unexpected petrol product heading.")

    if "Unleaded" not in column_text[3]:
        raise ValueError("Expected unleaded petrol heading.")

    diesel_text = column_text[4].casefold()

    if not all(value in diesel_text for value in ("diesel", "0.05%", "sulphur")):
        raise ValueError("Unexpected diesel product heading.")

    if "Illuminating Paraffin" not in column_text[6]:
        raise ValueError("Unexpected paraffin product heading.")

    # Expand shared product headings across their columns.
    products = {
        1: "Leaded Replacement Petrol",
        2: "Leaded Replacement Petrol",
        3: "Unleaded",
        4: "Diesel 0.05% sulphur",
        5: "Diesel 0.05% sulphur",
        6: "Illuminating Paraffin",
        7: "Illuminating Paraffin",
    }

    headers: dict[int, SourceHeader] = {}

    for series in FUEL_SERIES:
        column = series.source_column

        regions = [
            row[column]
            for row in header_rows
            if row[column].casefold() in {"inland", "reef", "coast", "coastal"}
        ]

        if len(regions) != 1:
            raise ValueError(f"Expected one region in column {column}, found {regions}")

        source_region = regions[0]

        if normalise_region(source_region) != series.region:
            raise ValueError(f"Region mismatch in column {column}: {source_region}")

        headers[column] = SourceHeader(
            source_column=column,
            source_product=products[column],
            source_region=source_region,
        )

    return headers


def transform_fuel_prices(
    data: dict[str, Any],
) -> list[FuelPriceRecord]:
    """Transform a Bronze fuel-price dataset into Silver records."""

    year = data["year"]
    records: list[FuelPriceRecord] = []

    if type(year) is not int:
        raise ValueError("Dataset year must be an integer.")

    if not data["tables"]:
        raise ValueError("No fuel-price tables found.")

    if len(data["tables"]) != 1:
        raise ValueError("Expected exactly one historical fuel-price table.")

    for table in data["tables"]:
        rows = table["rows"]

        headers = extract_source_headers(rows)
        monthly_rows = reconstruct_rows(rows)

        for monthly_row in monthly_rows:
            price_date = create_price_date(
                year,
                monthly_row.month,
            )

            for series in FUEL_SERIES:
                column = series.source_column
                header = headers[column]

                raw_price = monthly_row.prices[column - 1]

                price_cents = normalise_price(raw_price)

                price_zar = (
                    cents_to_zar(price_cents) if price_cents is not None else None
                )

                # Preserve the exact extracted cell and its row.
                source_rows = tuple(monthly_row.source_rows)

                if raw_price is not None:
                    matching_rows = [
                        index
                        for index in monthly_row.source_rows
                        if rows[index][column] is not None
                        and rows[index][column].strip() == raw_price
                    ]

                    if len(matching_rows) != 1:
                        raise ValueError(
                            f"Cannot identify source cell for "
                            f"{year}-{monthly_row.month:02d}, "
                            f"column {column}"
                        )

                    source_rows = tuple(matching_rows)
                    raw_price = rows[matching_rows[0]][column]

                record = FuelPriceRecord(
                    price_date=price_date,
                    year=year,
                    month=monthly_row.month,
                    series_id=series.series_id,
                    fuel_type=series.fuel_type,
                    fuel_grade=series.fuel_grade,
                    region=series.region,
                    source_region=header.source_region,
                    source_product=header.source_product,
                    price_basis=series.price_basis,
                    raw_price=raw_price,
                    price_cents_per_litre=price_cents,
                    price_zar_per_litre=price_zar,
                    is_missing=price_cents is None,
                    source_dataset_id=data["dataset_id"],
                    source_file=data["source_file"],
                    source_url=data["source_url"],
                    source_sha256=data["source_sha256"],
                    source_page=table["page_number"],
                    source_table=table["table_number"],
                    source_rows=source_rows,
                    source_column=column,
                )

                records.append(record)

    return records
