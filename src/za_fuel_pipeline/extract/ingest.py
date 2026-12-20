"""Orchestrate configuration-driven dataset ingestion."""

import argparse
import logging
from pathlib import Path

from za_fuel_pipeline.extract.downloader import (
    download_file,
    save_metadata,
)
from za_fuel_pipeline.extract.fuel_pdf import (
    extract_fuel_pdf,
    save_extracted_data,
)
from za_fuel_pipeline.extract.source_registry import load_sources

logger = logging.getLogger(__name__)


def ingest_sources(
    config_path: Path,
    bronze_dir: Path,
    source_group: str = "fuel_prices",
    force: bool = False,
) -> int:
    """Download and extract all registered source datasets."""

    sources = load_sources(config_path, source_group)

    if source_group != "fuel_prices":
        raise ValueError(f"Unsupported ingestion group: {source_group}")

    if any(source.format != "pdf" for source in sources):
        raise ValueError("Fuel-price ingestion currently supports PDF files only.")

    bronze_dir.mkdir(parents=True, exist_ok=True)

    completed = 0

    for source in sources:
        logger.info("Processing dataset: %s", source.id)

        output_path = bronze_dir / source.filename

        metadata = download_file(
            source.url,
            output_path,
            force=force,
        )

        metadata["dataset_id"] = source.id
        metadata["year"] = source.year
        metadata["source_group"] = source_group

        save_metadata(metadata, output_path)

        extracted_data = extract_fuel_pdf(output_path)

        extracted_data["dataset_id"] = source.id
        extracted_data["year"] = source.year
        extracted_data["source_url"] = source.url
        extracted_data["source_sha256"] = metadata["sha256"]

        json_path = output_path.with_suffix(".json")

        save_extracted_data(extracted_data, json_path)

        completed += 1

        logger.info("Dataset completed: %s", source.id)

    logger.info(
        "Ingestion complete: %s/%s datasets",
        completed,
        len(sources),
    )

    return completed


def main() -> None:
    """Run dataset ingestion from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(description="Ingest registered source datasets.")

    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/sources.json"),
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=Path("data/bronze"),
    )

    parser.add_argument(
        "--source-group",
        default="fuel_prices",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Force source files to be downloaded again.",
    )

    args = parser.parse_args()

    ingest_sources(
        config_path=args.config,
        bronze_dir=args.bronze_dir,
        source_group=args.source_group,
        force=args.force,
    )


if __name__ == "__main__":
    main()
