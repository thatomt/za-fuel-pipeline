import argparse
import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from za_fuel_pipeline.load.silver_writer import (
    DEFAULT_COMPRESSION,
    write_fuel_prices,
)
from za_fuel_pipeline.transform.fuel_prices import (
    FuelPriceRecord,
    transform_fuel_prices,
)
from za_fuel_pipeline.validation.anomalies import (
    DEFAULT_CHANGE_THRESHOLD,
)
from za_fuel_pipeline.validation.fuel_quality import QualityReport
from za_fuel_pipeline.validation.monthly_coverage import (
    load_allowed_missing_months,
    validate_monthly_coverage,
)
from za_fuel_pipeline.validation.quality import run_quality_checks
from za_fuel_pipeline.validation.reporting import save_quality_report
from za_fuel_pipeline.validation.source_coverage import (
    validate_bronze_sources,
)

logger = logging.getLogger(__name__)

DEFAULT_SOURCE_CONFIG = Path("config/sources.json")
DEFAULT_COVERAGE_CONFIG = Path("config/fuel_coverage.json")


@dataclass(frozen=True)
class SilverPipelineResult:
    """Summary of a successful Silver pipeline execution."""

    source_count: int
    output_path: Path
    quality_report_path: Path
    quality_report: QualityReport
    duration_seconds: float


def discover_bronze_files(bronze_dir: Path) -> list[Path]:
    """Discover extracted historical fuel-price JSON files."""

    if not bronze_dir.is_dir():
        raise FileNotFoundError(f"Bronze directory not found: {bronze_dir}")

    files = sorted(
        path
        for path in bronze_dir.glob("fuel_price_history_*.json")
        if path.is_file() and not path.name.endswith(".metadata.json")
    )

    if not files:
        raise FileNotFoundError(
            f"No extracted fuel-price datasets found in {bronze_dir}"
        )

    return files


def load_bronze_records(
    files: list[Path],
) -> list[FuelPriceRecord]:
    """Load and transform extracted Bronze datasets."""

    records: list[FuelPriceRecord] = []

    for path in files:
        logger.info("Transforming %s", path.name)

        try:
            data = json.loads(path.read_text(encoding="utf-8"))

            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")

            transformed = transform_fuel_prices(data)

        except Exception as exc:
            raise ValueError(f"Failed to transform {path.name}: {exc}") from exc

        records.extend(transformed)

        logger.info(
            "Transformed %d records from %s",
            len(transformed),
            path.name,
        )

    return records


def run_silver_pipeline(
    bronze_dir: Path,
    silver_dir: Path,
    threshold: Decimal = DEFAULT_CHANGE_THRESHOLD,
    compression: str = DEFAULT_COMPRESSION,
    source_config: Path = DEFAULT_SOURCE_CONFIG,
    coverage_config: Path = DEFAULT_COVERAGE_CONFIG,
) -> SilverPipelineResult:
    """Execute the validated Bronze-to-Silver pipeline."""

    started_at = perf_counter()

    if not threshold.is_finite() or threshold <= 0:
        raise ValueError("Anomaly threshold must be finite and positive.")

    logger.info("Starting Bronze-to-Silver pipeline")

    # Stage 1: Discover Bronze datasets.
    files = discover_bronze_files(bronze_dir)

    logger.info(
        "Discovered %d Bronze datasets",
        len(files),
    )

    # Stage 2: Verify registered sources and integrity.
    logger.info("Validating registered Bronze sources")

    sources = validate_bronze_sources(
        files,
        source_config,
    )

    logger.info(
        "Source integrity verified for %d registered datasets",
        len(sources),
    )

    # Stage 3: Load the missing-price coverage policy.
    allowed_missing_months = load_allowed_missing_months(coverage_config)

    logger.info(
        "Loaded %d documented missing-month exceptions",
        len(allowed_missing_months),
    )

    # Stage 4: Transform Bronze datasets.
    records = load_bronze_records(files)

    logger.info(
        "Transformation produced %d fuel-price records",
        len(records),
    )

    # Stage 5: Verify expected monthly coverage.
    logger.info("Validating expected monthly coverage")

    validate_monthly_coverage(
        records,
        sources,
        allowed_missing_months,
    )

    logger.info("Monthly coverage validation passed")

    # Stage 6: Execute structural and anomaly checks.
    report = run_quality_checks(
        records,
        threshold=threshold,
    )

    # Stage 7: Persist the quality report.
    report_path = save_quality_report(
        report,
        silver_dir / "quality_reports",
        threshold=threshold,
    )

    logger.info(
        "Quality validation: %d errors, %d warnings",
        report.error_count,
        report.warning_count,
    )

    if not report.passed:
        raise ValueError(
            "Silver pipeline stopped: "
            f"{report.error_count} validation errors. "
            f"See {report_path}"
        )

    # Stage 8: Publish the verified Silver dataset.
    output_path = write_fuel_prices(
        records,
        silver_dir / "fuel_prices.parquet",
        compression=compression,
    )

    duration = perf_counter() - started_at

    logger.info(
        "Silver pipeline completed in %.3f seconds",
        duration,
    )

    return SilverPipelineResult(
        source_count=len(sources),
        output_path=output_path,
        quality_report_path=report_path,
        quality_report=report,
        duration_seconds=duration,
    )


def main() -> int:
    """Run the Silver pipeline from the command line."""

    parser = argparse.ArgumentParser(
        description="Run the Bronze-to-Silver fuel-price pipeline."
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=Path("data/bronze"),
    )

    parser.add_argument(
        "--silver-dir",
        type=Path,
        default=Path("data/silver"),
    )

    parser.add_argument(
        "--threshold",
        type=Decimal,
        default=DEFAULT_CHANGE_THRESHOLD,
    )

    parser.add_argument(
        "--compression",
        default=DEFAULT_COMPRESSION,
        choices=["zstd", "snappy", "gzip", "none"],
    )

    parser.add_argument(
        "--source-config",
        type=Path,
        default=DEFAULT_SOURCE_CONFIG,
        help="Path to the registered source configuration.",
    )

    parser.add_argument(
        "--coverage-config",
        type=Path,
        default=DEFAULT_COVERAGE_CONFIG,
        help="Path to the monthly coverage policy.",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    try:
        result = run_silver_pipeline(
            bronze_dir=args.bronze_dir,
            silver_dir=args.silver_dir,
            threshold=args.threshold,
            compression=args.compression,
            source_config=args.source_config,
            coverage_config=args.coverage_config,
        )

    except Exception:
        logger.exception("Silver pipeline failed")
        return 1

    report = result.quality_report

    print("\n" + "=" * 60)
    print("SILVER PIPELINE EXECUTION SUMMARY")
    print("=" * 60)
    print("Source datasets:", result.source_count)
    print("Total records:", report.total_records)
    print("Available records:", report.available_records)
    print("Missing records:", report.missing_records)
    print(f"Completeness: {report.completeness:.2f}%")
    print("Errors:", report.error_count)
    print("Warnings:", report.warning_count)
    print("Parquet output:", result.output_path)
    print("Quality report:", result.quality_report_path)
    print(f"Duration: {result.duration_seconds:.3f} seconds")
    print("Status: SUCCESS")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
