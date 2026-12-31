import calendar
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

MIN_YEAR = 1900
MAX_YEAR = 2100

MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class DateDimensionRecord:
    """Represent a single monthly date dimension record."""

    date_key: int
    calendar_date: date
    year: int
    month: int
    month_name: str
    month_abbreviation: str
    quarter: int
    quarter_label: str
    half_year: int
    year_month: str
    year_quarter: str
    days_in_month: int
    is_leap_year: bool

    def to_dict(self) -> dict[str, Any]:
        """Convert the record into a database-compatible dictionary."""

        return asdict(self)


def validate_calendar_date(value: date) -> None:
    """Validate a monthly calendar date."""

    if type(value) is not date:
        raise TypeError("Calendar value must be a date.")

    if not MIN_YEAR <= value.year <= MAX_YEAR:
        raise ValueError(f"Calendar year must be between {MIN_YEAR} and {MAX_YEAR}.")

    if value.day != 1:
        raise ValueError("Calendar date must be the first day of the month.")


def create_date_key(value: date) -> int:
    """Create a deterministic YYYYMM date key."""

    validate_calendar_date(value)

    return value.year * 100 + value.month


def calculate_quarter(month: int) -> int:
    """Calculate the calendar quarter for a month."""

    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError("Month must be an integer between 1 and 12.")

    return (month - 1) // 3 + 1


def calculate_half_year(month: int) -> int:
    """Calculate the calendar half-year for a month."""

    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError("Month must be an integer between 1 and 12.")

    return 1 if month <= 6 else 2


def build_date_record(value: date) -> DateDimensionRecord:
    """Generate a complete monthly date dimension record."""

    validate_calendar_date(value)

    year = value.year
    month = value.month
    quarter = calculate_quarter(month)
    month_name = MONTH_NAMES[month - 1]

    return DateDimensionRecord(
        date_key=create_date_key(value),
        calendar_date=value,
        year=year,
        month=month,
        month_name=month_name,
        month_abbreviation=month_name[:3],
        quarter=quarter,
        quarter_label=f"Q{quarter}",
        half_year=calculate_half_year(month),
        year_month=f"{year:04d}-{month:02d}",
        year_quarter=f"{year:04d}-Q{quarter}",
        days_in_month=calendar.monthrange(year, month)[1],
        is_leap_year=calendar.isleap(year),
    )


def next_month(value: date) -> date:
    """Return the first day of the following month."""

    validate_calendar_date(value)

    if value.year == MAX_YEAR and value.month == 12:
        raise ValueError("Next month exceeds the supported calendar range.")

    if value.month == 12:
        return date(value.year + 1, 1, 1)

    return date(value.year, value.month + 1, 1)


def generate_monthly_dates(
    start_date: date,
    end_date: date,
) -> list[date]:
    """Generate consecutive monthly dates, including both boundaries."""

    validate_calendar_date(start_date)
    validate_calendar_date(end_date)

    if start_date > end_date:
        raise ValueError("Start date must not be after end date.")

    dates = []
    current = start_date

    while True:
        dates.append(current)

        if current == end_date:
            break

        current = next_month(current)

    return dates


def generate_date_dimension(
    start_date: date,
    end_date: date,
) -> list[DateDimensionRecord]:
    """Generate monthly date dimension records."""

    return [
        build_date_record(value)
        for value in generate_monthly_dates(start_date, end_date)
    ]


def validate_date_record(record: DateDimensionRecord) -> None:
    """Verify that all record attributes match its calendar date."""

    expected = build_date_record(record.calendar_date)

    for field_name, expected_value in expected.to_dict().items():
        actual_value = getattr(record, field_name)

        if (
            type(actual_value) is not type(expected_value)
            or actual_value != expected_value
        ):
            raise ValueError(
                f"Inconsistent date dimension field: {field_name}. "
                f"Expected {expected_value!r}, received {actual_value!r}."
            )


def validate_date_dimension(
    records: list[DateDimensionRecord],
) -> None:
    """Validate date records, uniqueness and monthly continuity."""

    if not records:
        raise ValueError("Date dimension must not be empty.")

    seen_keys: set[int] = set()
    previous_date: date | None = None

    for record in records:
        validate_date_record(record)

        if record.date_key in seen_keys:
            raise ValueError(f"Duplicate date key: {record.date_key}.")

        seen_keys.add(record.date_key)

        if previous_date is not None:
            if record.calendar_date <= previous_date:
                raise ValueError(
                    "Date dimension records must be chronologically ordered."
                )

            if record.calendar_date != next_month(previous_date):
                raise ValueError("Date dimension contains a missing monthly period.")

        previous_date = record.calendar_date
