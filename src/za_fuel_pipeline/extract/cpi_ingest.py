import argparse
import logging
from pathlib import Path

from za_fuel_pipeline.extract.downloader import (
    download_file,
    save_metadata,
)
from za_fuel_pipeline.extract.source_registry import load_sources

logger = logging.getLogger(__name__)

SOURCE_GROUP = "inflation"

DEFAULT_CONFIG = Path("config/sources.json")
DEFAULT_BRONZE_DIR = Path("data/bronze/inflation")


def ingest_cpi_sources(
    config_path: Path,
    bronze_dir: Path,
    force: bool = False,
    local_only: bool = False,
) -> int:
    """Acquire and validate all registered CPI source archives."""

    if force and local_only:
        raise ValueError("Force download and local-only mode cannot be combined.")

    sources = load_sources(config_path, SOURCE_GROUP)

    if any(source.format != "zip" for source in sources):
        raise ValueError("CPI ingestion currently supports ZIP files only.")

    if local_only:
        for source in sources:
            output_path = bronze_dir / source.filename

            if not output_path.is_file():
                raise FileNotFoundError(f"Local CPI archive not found: {output_path}")

    bronze_dir.mkdir(parents=True, exist_ok=True)

    completed = 0

    for source in sources:
        logger.info("Processing CPI dataset: %s", source.id)

        output_path = bronze_dir / source.filename

        metadata = download_file(
            source.url,
            output_path,
            force=force,
        )

        metadata["dataset_id"] = source.id
        metadata["year"] = source.year
        metadata["source_group"] = SOURCE_GROUP
        metadata["format"] = source.format

        metadata["acquisition_method"] = (
            "remote_download" if metadata["downloaded"] else "local_reuse"
        )

        metadata["validation_status"] = "passed"
        metadata["checksum_algorithm"] = "SHA-256"

        save_metadata(metadata, output_path)

        completed += 1

        logger.info(
            "CPI dataset completed: %s | method=%s",
            source.id,
            metadata["acquisition_method"],
        )

    logger.info(
        "CPI acquisition complete: %s/%s datasets",
        completed,
        len(sources),
    )

    return completed


def main() -> int:
    """Run CPI acquisition from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Acquire registered Stats SA CPI datasets."
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="Path to the source registry.",
    )

    parser.add_argument(
        "--bronze-dir",
        type=Path,
        default=DEFAULT_BRONZE_DIR,
        help="Directory for CPI source archives.",
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--force",
        action="store_true",
        help="Download source archives again.",
    )

    mode.add_argument(
        "--local-only",
        action="store_true",
        help="Require existing local source archives.",
    )

    args = parser.parse_args()

    try:
        completed = ingest_cpi_sources(
            config_path=args.config,
            bronze_dir=args.bronze_dir,
            force=args.force,
            local_only=args.local_only,
        )

    except Exception as exc:
        logger.error("CPI acquisition failed: %s", exc)
        return 1

    print(f"CPI datasets successfully acquired: {completed}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
