import argparse
import logging
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from za_fuel_pipeline.extract.cpi_excel import (
    extract_cpi_excel,
    save_extracted_cpi,
)
from za_fuel_pipeline.extract.cpi_ingest import ingest_cpi_sources
from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
    load_sources,
)
from za_fuel_pipeline.validation.cpi_source import validate_cpi_source

logger = logging.getLogger(__name__)

SOURCE_GROUP = "inflation"

DEFAULT_CONFIG = Path("config/sources.json")

DEFAULT_BRONZE_DIR = Path("data/bronze/inflation")


@dataclass(frozen=True)
class CpiDatasetResult:
    """Execution results for one CPI dataset."""

    dataset_id: str
    archive_path: Path
    output_path: Path
    source_sha256: str
    total_series: int
    unique_series_ids: int
    total_periods: int
    total_observations: int
    populated_observations: int
    missing_observations: int
    first_period: str
    last_period: str


@dataclass(frozen=True)
class CpiBronzeResult:
    """Execution results for the complete CPI Bronze pipeline."""

    datasets: tuple[CpiDatasetResult, ...]
    duration_seconds: float

    @property
    def source_count(self) -> int:
        """Return the number of processed datasets."""

        return len(self.datasets)

    @property
    def total_observations(self) -> int:
        """Return the total number of observation positions."""

        return sum(dataset.total_observations for dataset in self.datasets)

    @property
    def populated_observations(self) -> int:
        """Return the number of populated observations."""

        return sum(dataset.populated_observations for dataset in self.datasets)

    @property
    def missing_observations(self) -> int:
        """Return the number of missing observations."""

        return sum(dataset.missing_observations for dataset in self.datasets)

    @property
    def completeness(self) -> float:
        """Return observation completeness as a percentage."""

        if self.total_observations == 0:
            return 0.0

        return self.populated_observations / self.total_observations * 100


def validate_existing_archives(
    sources: list[DatasetSource],
    bronze_dir: Path,
    local_only: bool = False,
) -> None:
    """Validate existing archives before acquisition."""

    for source in sources:
        archive_path = bronze_dir / source.filename

        metadata_path = archive_path.with_name(archive_path.name + ".metadata.json")

        if not archive_path.is_file():
            if local_only:
                raise FileNotFoundError(f"Local CPI archive not found: {archive_path}")

            if metadata_path.exists():
                raise FileNotFoundError(
                    f"CPI metadata exists without its archive: {archive_path}"
                )

            continue

        if metadata_path.exists():
            validate_cpi_source(
                archive_path,
                source,
            )
        else:
            logger.warning(
                "Existing CPI archive has no acquisition metadata: %s. "
                "The acquisition stage will establish its initial metadata.",
                archive_path.name,
            )


def process_cpi_dataset(
    source: DatasetSource,
    bronze_dir: Path,
) -> CpiDatasetResult:
    """Validate and extract one registered CPI dataset."""

    archive_path = bronze_dir / source.filename

    metadata = validate_cpi_source(
        archive_path,
        source,
    )

    logger.info(
        "Extracting CPI dataset: %s",
        source.id,
    )

    data = extract_cpi_excel(archive_path)

    if data["source_sha256"] != metadata["sha256"]:
        raise ValueError(f"CPI extraction checksum mismatch: {source.id}")

    if data["source_file"] != source.filename:
        raise ValueError(f"CPI extraction filename mismatch: {source.id}")

    data.update(
        {
            "dataset_id": source.id,
            "year": source.year,
            "source_group": SOURCE_GROUP,
            "source_url": source.url,
            "acquisition_method": metadata["acquisition_method"],
            "source_file_size_bytes": metadata["file_size_bytes"],
        }
    )

    output_path = archive_path.with_suffix(".json")

    save_extracted_cpi(
        data,
        output_path,
    )

    return CpiDatasetResult(
        dataset_id=source.id,
        archive_path=archive_path,
        output_path=output_path,
        source_sha256=data["source_sha256"],
        total_series=data["total_series"],
        unique_series_ids=data["unique_series_ids"],
        total_periods=data["total_periods"],
        total_observations=data["total_observations"],
        populated_observations=data["populated_observations"],
        missing_observations=data["missing_observations"],
        first_period=data["first_period"],
        last_period=data["last_period"],
    )


def run_cpi_bronze_pipeline(
    config_path: Path = DEFAULT_CONFIG,
    bronze_dir: Path = DEFAULT_BRONZE_DIR,
    force: bool = False,
    local_only: bool = False,
) -> CpiBronzeResult:
    """Execute CPI acquisition, validation and extraction."""

    start_time = perf_counter()

    if force and local_only:
        raise ValueError("Force download and local-only mode are mutually exclusive.")

    sources = load_sources(
        config_path,
        SOURCE_GROUP,
    )

    for source in sources:
        if source.format != "zip":
            raise ValueError(f"Unsupported CPI source format: {source.format}")

    logger.info(
        "Starting CPI Bronze pipeline with %s registered datasets",
        len(sources),
    )

    if not force:
        validate_existing_archives(
            sources,
            bronze_dir,
            local_only=local_only,
        )

    acquired_count = ingest_cpi_sources(
        config_path=config_path,
        bronze_dir=bronze_dir,
        force=force,
        local_only=local_only,
    )

    if acquired_count != len(sources):
        raise ValueError(
            "CPI acquisition count mismatch: "
            f"expected {len(sources)}, "
            f"received {acquired_count}."
        )

    results: list[CpiDatasetResult] = []

    for source in sources:
        result = process_cpi_dataset(
            source,
            bronze_dir,
        )

        results.append(result)

    duration = perf_counter() - start_time

    logger.info(
        "CPI Bronze pipeline completed in %.2f seconds",
        duration,
    )

    return CpiBronzeResult(
        datasets=tuple(results),
        duration_seconds=duration,
    )


def print_pipeline_summary(
    result: CpiBronzeResult,
) -> None:
    """Display a human-readable pipeline execution summary."""

    print()
    print("=" * 70)
    print("CPI BRONZE PIPELINE SUMMARY")
    print("=" * 70)

    print(f"Datasets processed: {result.source_count}")
    print(f"Total observations: {result.total_observations:,}")
    print(f"Populated observations: {result.populated_observations:,}")
    print(f"Missing observations: {result.missing_observations:,}")
    print(f"Completeness: {result.completeness:.2f}%")
    print(f"Execution time: {result.duration_seconds:.2f} seconds")

    for dataset in result.datasets:
        print()
        print("-" * 70)
        print(f"Dataset: {dataset.dataset_id}")
        print(f"Archive: {dataset.archive_path}")
        print(f"Output: {dataset.output_path}")
        print(f"SHA-256: {dataset.source_sha256}")
        print(f"Series rows: {dataset.total_series:,}")
        print(f"Unique series IDs: {dataset.unique_series_ids:,}")
        print(f"Monthly periods: {dataset.total_periods:,}")
        print(f"First period: {dataset.first_period}")
        print(f"Last period: {dataset.last_period}")
        print(f"Observations: {dataset.total_observations:,}")
        print(f"Populated: {dataset.populated_observations:,}")
        print(f"Missing: {dataset.missing_observations:,}")

    print()
    print("=" * 70)
    print("CPI BRONZE PIPELINE COMPLETED SUCCESSFULLY")
    print("=" * 70)


def main() -> int:
    """Run the CPI Bronze pipeline from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        description=("Execute the configuration-driven CPI Bronze pipeline.")
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="Path to the source registry configuration.",
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=DEFAULT_BRONZE_DIR,
        help="Directory for CPI Bronze datasets.",
    )

    acquisition_mode = parser.add_mutually_exclusive_group()

    acquisition_mode.add_argument(
        "--force",
        action="store_true",
        help="Force fresh downloads of registered CPI archives.",
    )

    acquisition_mode.add_argument(
        "--local-only",
        action="store_true",
        help="Process locally available CPI archives.",
    )

    args = parser.parse_args()

    try:
        result = run_cpi_bronze_pipeline(
            config_path=args.config,
            bronze_dir=args.bronze_dir,
            force=args.force,
            local_only=args.local_only,
        )
    except Exception as exc:
        logger.error(
            "CPI Bronze pipeline failed: %s",
            exc,
        )
        return 1

    print_pipeline_summary(result)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
