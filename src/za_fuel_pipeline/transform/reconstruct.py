"""Reconstruct fragmented monthly fuel-price table rows."""

from collections.abc import Sequence
from dataclasses import dataclass

from za_fuel_pipeline.transform.normalise import normalise_month

EXPECTED_COLUMNS = 8
PRICE_COLUMNS = 7


@dataclass
class MonthlyRow:
    """Represent a reconstructed monthly fuel-price row."""

    month: int
    prices: list[str | None]
    source_rows: list[int]


def clean_cell(value: str | None) -> str | None:
    """Convert empty cells to None while preserving raw values."""

    if value is None or not value.strip():
        return None

    return value.strip()


def find_data_rows(
    rows: list[list[str | None]],
) -> list[tuple[int, list[str | None]]]:
    """Identify monthly data rows between the header and footer."""

    data_rows: list[tuple[int, list[str | None]]] = []
    header_found = False

    for index, row in enumerate(rows):
        if len(row) != EXPECTED_COLUMNS:
            raise ValueError(f"Unexpected column count at row {index}: {len(row)}")

        cleaned = [clean_cell(value) for value in row]

        if not header_found:
            if cleaned[1:4] == ["93", "95", "95"]:
                header_found = True

            continue

        label = (cleaned[0] or "").casefold()

        if label in {"ytd", "avg", "ytd avg"}:
            break

        if all(value is None for value in cleaned):
            continue

        data_rows.append((index, cleaned))

    if not header_found:
        raise ValueError("Fuel-price table header not found.")

    if not data_rows:
        raise ValueError("No monthly data rows found.")

    return data_rows


def merge_fragment(
    monthly_row: MonthlyRow,
    prices: list[str | None],
    source_index: int,
) -> None:
    """Merge a price fragment without overwriting existing values."""

    if len(prices) != PRICE_COLUMNS:
        raise ValueError("Invalid number of price columns.")

    for index, value in enumerate(prices):
        if value is None:
            continue

        if monthly_row.prices[index] is not None:
            raise ValueError(
                f"Conflicting price for month {monthly_row.month}, column {index + 1}"
            )

    for index, value in enumerate(prices):
        if value is not None:
            monthly_row.prices[index] = value

    monthly_row.source_rows.append(source_index)
    monthly_row.source_rows.sort()


def can_merge(
    monthly_row: MonthlyRow,
    prices: Sequence[str | None],
) -> bool:
    """Check whether a fragment fits an existing monthly row."""

    return all(
        existing is None or incoming is None
        for existing, incoming in zip(
            monthly_row.prices,
            prices,
            strict=True,
        )
    )


def reconstruct_rows(
    rows: list[list[str | None]],
) -> list[MonthlyRow]:
    """Reconstruct monthly records from fragmented PDF rows."""

    data_rows = find_data_rows(rows)

    monthly_rows: dict[int, MonthlyRow] = {}
    positions: dict[int, int] = {}

    # First pass: identify explicit month labels.
    for position, (source_index, row) in enumerate(data_rows):
        month = normalise_month(row[0])

        if month is None:
            if row[0] is not None:
                raise ValueError(
                    f"Unexpected row label at row {source_index}: {row[0]}"
                )

            continue

        if month in monthly_rows:
            raise ValueError(f"Duplicate month: {month}")

        monthly_rows[month] = MonthlyRow(
            month=month,
            prices=row[1:],
            source_rows=[source_index],
        )

        positions[position] = month

    if list(monthly_rows) != list(range(1, 13)):
        raise ValueError("Expected January to December in chronological order.")

    # Second pass: assign unlabelled price fragments.
    for position, (source_index, row) in enumerate(data_rows):
        if position in positions:
            continue

        prices = row[1:]

        previous_positions = [pos for pos in positions if pos < position]

        next_positions = [pos for pos in positions if pos > position]

        candidate_months: list[int] = []

        if previous_positions:
            candidate_months.append(positions[max(previous_positions)])

        if next_positions:
            candidate_months.append(positions[min(next_positions)])

        candidates = [
            monthly_rows[month]
            for month in candidate_months
            if can_merge(monthly_rows[month], prices)
        ]

        if len(candidates) != 1:
            raise ValueError(
                f"Cannot uniquely assign price fragment "
                f"at source row {source_index}. "
                f"Candidate months: "
                f"{[candidate.month for candidate in candidates]}"
            )

        merge_fragment(
            candidates[0],
            prices,
            source_index,
        )

    return list(monthly_rows.values())
