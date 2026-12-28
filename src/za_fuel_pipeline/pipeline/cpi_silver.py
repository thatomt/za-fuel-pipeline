import argparse
import logging
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
    load_sources,
)
from za_fuel_pipeline.load.cpi_silver_writer import (
    DEFAULT_COMPRESSION,
    SUPPORTED_COMPRESSIONS,
    validate_compression,
    write_cpi_observations,
)
from za_fuel_pipeline.transform.cpi_series import (
    load_cpi_series_registry,
)
from za_fuel_pipeline.transform.cpi_transform import (
    transform_cpi_observations,
)
from za_fuel_pipeline.transform.inflation import (
    DEFAULT_DECIMAL_PLACES,
    calculate_inflation,
    validate_decimal_places,
)
from za_fuel_pipeline.validation.cpi_coverage import (
    CpiCoverageReport,
    load_cpi_coverage_config,
    validate_cpi_coverage,
)
from za_fuel_pipeline.validation.cpi_lineage import (
    CpiLineageReport,
    load_bronze_cpi,
    reconcile_cpi_lineage,
)
from za_fuel_pipeline.validation.cpi_quality import (
    CpiQualityReport,
    validate_cpi_observations,
)
from za_fuel_pipeline.validation.cpi_reporting import (
    save_cpi_validation_report,
)

logger = logging.getLogger(__name__)

SOURCE_GROUP = "inflation"

DEFAULT_SOURCE_CONFIG = Path("config/sources.json")

DEFAULT_SERIES_CONFIG = Path("config/cpi_series.json")

DEFAULT_COVERAGE_CONFIG = Path("config/cpi_coverage.json")

DEFAULT_BRONZE_DIR = Path("data/bronze/inflation")

DEFAULT_SILVER_DIR = Path("data/silver/inflation")

OUTPUT_FILENAME = "cpi_observations.parquet"


@dataclass(frozen=True)
class CpiSilverResult:
    """Result of a successful CPI Silver pipeline execution."""

    dataset_id: str
    archive_path: Path
    bronze_path: Path
    output_path: Path
    validation_report_path: Path
    quality_report: CpiQualityReport
    coverage_report: CpiCoverageReport
    lineage_report: CpiLineageReport
    compression: str
    decimal_places: int
    duration_seconds: float

    @property
    def total_records(self) -> int:
        """Return the total number of published observations."""

        return self.quality_report.total_records

    @property
    def validation_passed(self) -> bool:
        """Return the combined validation status."""

        return (
            self.quality_report.passed
            and self.coverage_report.passed
            and self.lineage_report.passed
        )


def select_cpi_source(
    config_path: Path,
    dataset_id: str | None = None,
) -> DatasetSource:
    """Select exactly one registered CPI historical snapshot."""

    sources = load_sources(
        config_path,
        SOURCE_GROUP,
    )

    if dataset_id is None:
        if len(sources) != 1:
            raise ValueError(
                "Multiple CPI snapshots are registered. "
                "Specify a dataset ID explicitly."
            )

        source = sources[0]

    else:
        matches = [source for source in sources if source.id == dataset_id]

        if len(matches) != 1:
            raise ValueError(f"Unknown CPI dataset ID: {dataset_id!r}.")

        source = matches[0]

    if source.format != "zip":
        raise ValueError("CPI Silver requires a registered ZIP source.")

    return source


def resolve_bronze_paths(
    source: DatasetSource,
    bronze_dir: Path,
) -> tuple[Path, Path]:
    """Locate the required local Bronze source files."""

    if not bronze_dir.is_dir():
        raise FileNotFoundError(f"CPI Bronze directory not found: {bronze_dir}")

    archive_path = bronze_dir / source.filename

    bronze_path = archive_path.with_suffix(".json")

    metadata_path = archive_path.with_name(f"{archive_path.name}.metadata.json")

    required_files = (
        archive_path,
        bronze_path,
        metadata_path,
    )

    for path in required_files:
        if not path.is_file():
            raise FileNotFoundError(f"Required CPI Bronze file not found: {path}")

    return archive_path, bronze_path


def enforce_validation_gate(
    quality: CpiQualityReport,
    coverage: CpiCoverageReport,
    lineage: CpiLineageReport,
    report_path: Path,
) -> None:
    """Prevent publication when any validation engine fails."""

    failures = []

    if not quality.passed:
        failures.append("data quality")

    if not coverage.passed:
        failures.append("historical coverage")

    if not lineage.passed:
        failures.append("source lineage")

    if failures:
        raise ValueError(
            "CPI Silver validation failed: "
            f"{', '.join(failures)}. "
            f"See validation report: {report_path}"
        )


def run_cpi_silver_pipeline(
    source_config: Path = DEFAULT_SOURCE_CONFIG,
    series_config: Path = DEFAULT_SERIES_CONFIG,
    coverage_config: Path = DEFAULT_COVERAGE_CONFIG,
    bronze_dir: Path = DEFAULT_BRONZE_DIR,
    silver_dir: Path = DEFAULT_SILVER_DIR,
    dataset_id: str | None = None,
    compression: str = DEFAULT_COMPRESSION,
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> CpiSilverResult:
    """Transform, validate and publish one CPI historical snapshot."""

    started = perf_counter()

    validate_decimal_places(decimal_places)

    validate_compression(compression)

    logger.info("Starting CPI Silver pipeline.")

    source = select_cpi_source(
        source_config,
        dataset_id,
    )

    registry = load_cpi_series_registry(
        series_config,
    )

    coverage_settings = load_cpi_coverage_config(
        coverage_config,
    )

    archive_path, bronze_path = resolve_bronze_paths(
        source,
        bronze_dir,
    )

    logger.info(
        "Selected CPI dataset: %s",
        source.id,
    )

    logger.info(
        "Loading CPI Bronze dataset: %s",
        bronze_path,
    )

    data = load_bronze_cpi(bronze_path)

    observations = transform_cpi_observations(
        data,
        registry,
    )

    logger.info(
        "Transformed %d CPI observations.",
        len(observations),
    )

    records = calculate_inflation(
        observations,
        decimal_places,
    )

    logger.info(
        "Calculated CPI inflation rates using %d decimal places.",
        decimal_places,
    )

    quality = validate_cpi_observations(
        records,
        registry,
        decimal_places,
    )

    logger.info(
        "CPI quality validation: %s",
        "PASSED" if quality.passed else "FAILED",
    )

    coverage = validate_cpi_coverage(
        records,
        registry,
        coverage_settings,
    )

    logger.info(
        "CPI historical coverage validation: %s",
        "PASSED" if coverage.passed else "FAILED",
    )

    lineage = reconcile_cpi_lineage(
        records,
        bronze_path,
        archive_path,
        source,
        registry,
    )

    logger.info(
        "CPI source lineage reconciliation: %s",
        "PASSED" if lineage.passed else "FAILED",
    )

    report_path = save_cpi_validation_report(
        quality,
        coverage,
        lineage,
        silver_dir / "reports",
        decimal_places,
    )

    if not report_path.is_file():
        raise RuntimeError("CPI validation report was not persisted.")

    enforce_validation_gate(
        quality,
        coverage,
        lineage,
        report_path,
    )

    output_path = write_cpi_observations(
        records,
        registry,
        silver_dir / OUTPUT_FILENAME,
        compression=compression,
        decimal_places=decimal_places,
    )

    duration = perf_counter() - started

    logger.info(
        "CPI Silver pipeline completed in %.4f seconds.",
        duration,
    )

    return CpiSilverResult(
        dataset_id=source.id,
        archive_path=archive_path,
        bronze_path=bronze_path,
        output_path=output_path,
        validation_report_path=report_path,
        quality_report=quality,
        coverage_report=coverage,
        lineage_report=lineage,
        compression=compression,
        decimal_places=decimal_places,
        duration_seconds=duration,
    )


def print_pipeline_summary(
    result: CpiSilverResult,
) -> None:
    """Display a successful CPI Silver execution summary."""

    quality = result.quality_report
    coverage = result.coverage_report
    lineage = result.lineage_report

    print()
    print("=" * 85)
    print("CPI SILVER PIPELINE SUMMARY")
    print("=" * 85)

    print(f"Dataset ID:             {result.dataset_id}")
    print(f"Total observations:     {result.total_records:,}")
    print(f"Available CPI indices:  {quality.available_indices:,}")
    print(f"Missing CPI indices:    {quality.missing_indices:,}")
    print(f"Available MoM rates:    {quality.available_mom_rates:,}")
    print(f"Available YoY rates:    {quality.available_yoy_rates:,}")

    print(f"Historical coverage:    {coverage.coverage_percentage:.2f}%")

    print(f"Source reconciliation:  {lineage.reconciliation_percentage:.2f}%")

    print(f"Quality errors:         {quality.error_count}")
    print(f"Quality warnings:       {quality.warning_count}")

    print(f"Validation passed:      {result.validation_passed}")

    print(f"Compression:            {result.compression}")
    print(f"Decimal places:         {result.decimal_places}")

    print(f"Parquet file size:      {result.output_path.stat().st_size:,} bytes")

    print(f"Execution duration:     {result.duration_seconds:.4f} seconds")

    print()
    print(f"Parquet output: {result.output_path}")

    print(f"Validation report: {result.validation_report_path}")

    print()
    print("CPI SILVER PIPELINE COMPLETED SUCCESSFULLY")


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point for CPI Silver processing."""

    parser = argparse.ArgumentParser(
        description=(
            "Transform and validate local CPI Bronze data "
            "and publish the CPI Silver Parquet dataset."
        ),
    )

    parser.add_argument(
        "--source-config",
        type=Path,
        default=DEFAULT_SOURCE_CONFIG,
        help="Path to the source registry.",
    )

    parser.add_argument(
        "--series-config",
        type=Path,
        default=DEFAULT_SERIES_CONFIG,
        help="Path to the CPI series registry.",
    )

    parser.add_argument(
        "--coverage-config",
        type=Path,
        default=DEFAULT_COVERAGE_CONFIG,
        help="Path to the CPI historical coverage configuration.",
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=DEFAULT_BRONZE_DIR,
        help="Directory containing local CPI Bronze files.",
    )

    parser.add_argument(
        "--silver-dir",
        type=Path,
        default=DEFAULT_SILVER_DIR,
        help="Directory for CPI Silver outputs.",
    )

    parser.add_argument(
        "--dataset-id",
        default=None,
        help="Explicit registered CPI historical snapshot ID.",
    )

    parser.add_argument(
        "--compression",
        choices=sorted(SUPPORTED_COMPRESSIONS),
        default=DEFAULT_COMPRESSION,
        help="Parquet compression codec.",
    )

    parser.add_argument(
        "--decimal-places",
        type=int,
        default=DEFAULT_DECIMAL_PLACES,
        help="Inflation calculation precision.",
    )

    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format=("%(asctime)s | %(levelname)s | %(name)s | %(message)s"),
    )

    try:
        result = run_cpi_silver_pipeline(
            source_config=args.source_config,
            series_config=args.series_config,
            coverage_config=args.coverage_config,
            bronze_dir=args.bronze_dir,
            silver_dir=args.silver_dir,
            dataset_id=args.dataset_id,
            compression=args.compression,
            decimal_places=args.decimal_places,
        )

        print_pipeline_summary(result)

    except Exception:
        logger.exception("CPI Silver pipeline failed.")

        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
