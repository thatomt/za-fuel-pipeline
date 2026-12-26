from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class CpiObservation:
    """Represent a monthly CPI observation with source lineage."""

    # Temporal fields
    observation_date: date
    year: int
    month: int

    # Series identification
    series_id: str
    series_name: str
    series_group: str
    source_series_id: str
    source_category: str
    source_description: str | None
    source_detail: str | None
    geography: str
    measurement_type: str
    index_base_period: str
    frequency: str
    source_start_period: str

    # Observation values
    raw_index_value: str | None
    index_value: Decimal | None
    mom_inflation_pct: Decimal | None
    yoy_inflation_pct: Decimal | None
    is_missing: bool

    # Source lineage
    source_dataset_id: str
    source_file: str
    source_url: str
    source_sha256: str
    source_workbook: str
    source_worksheet: str
    source_row: int
    source_period_header: str

    @property
    def primary_key(self) -> tuple[date, str]:
        """Return the logical primary key."""

        return self.observation_date, self.series_id

    @property
    def has_mom_inflation(self) -> bool:
        """Indicate whether monthly inflation is available."""

        return self.mom_inflation_pct is not None

    @property
    def has_yoy_inflation(self) -> bool:
        """Indicate whether annual inflation is available."""

        return self.yoy_inflation_pct is not None
