"""Download and validate source datasets."""

import argparse
import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from za_fuel_pipeline.extract.archive import validate_zip

logger = logging.getLogger(__name__)


def create_session() -> requests.Session:
    """Create an HTTP session with automatic retries."""

    retry_strategy = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )

    adapter = HTTPAdapter(max_retries=retry_strategy)

    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    session.headers.update({"User-Agent": "ZA-Fuel-Pipeline/0.1.0"})

    return session


def calculate_checksum(file_path: Path) -> str:
    """Calculate the SHA-256 checksum of a file."""

    checksum = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(lambda: file.read(8192), b""):
            checksum.update(chunk)

    return checksum.hexdigest()


def validate_pdf(file_path: Path) -> None:
    """Check that a file begins with a valid PDF signature."""

    with file_path.open("rb") as file:
        signature = file.read(5)

    if signature != b"%PDF-":
        raise ValueError(f"Invalid PDF signature: {file_path.name}")


def validate_downloaded_file(
    file_path: Path,
    expected_suffix: str,
) -> None:
    """Validate a source file according to its expected format."""

    suffix = expected_suffix.lower()

    if suffix == ".pdf":
        validate_pdf(file_path)

    elif suffix == ".zip":
        validate_zip(file_path)


def download_file(
    url: str,
    output_path: Path,
    force: bool = False,
) -> dict[str, Any]:
    """Download a source file and return its metadata."""

    output_path.parent.mkdir(parents=True, exist_ok=True)

    downloaded = False

    if output_path.exists() and not force:
        logger.info("File already exists: %s", output_path)

        validate_downloaded_file(
            output_path,
            output_path.suffix,
        )

    else:
        temporary_path = output_path.with_name(output_path.name + ".part")

        logger.info("Downloading %s", url)

        try:
            with create_session() as session:
                with session.get(
                    url,
                    stream=True,
                    timeout=(10, 60),
                ) as response:
                    response.raise_for_status()

                    with temporary_path.open("wb") as file:
                        for chunk in response.iter_content(chunk_size=8192):
                            if chunk:
                                file.write(chunk)

            if temporary_path.stat().st_size == 0:
                raise ValueError("Downloaded file is empty.")

            validate_downloaded_file(
                temporary_path,
                output_path.suffix,
            )

            temporary_path.replace(output_path)
            downloaded = True

            logger.info("Download complete: %s", output_path)

        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise

    return {
        "source_url": url,
        "filename": output_path.name,
        "file_size_bytes": output_path.stat().st_size,
        "sha256": calculate_checksum(output_path),
        "processed_at": datetime.now(UTC).isoformat(),
        "downloaded": downloaded,
    }


def save_metadata(
    metadata: dict[str, Any],
    output_path: Path,
) -> None:
    """Save source metadata as JSON."""

    metadata_path = output_path.with_name(output_path.name + ".metadata.json")

    with metadata_path.open("w", encoding="utf-8") as file:
        json.dump(metadata, file, indent=4)

    logger.info("Metadata saved to %s", metadata_path)


def main() -> None:
    """Run the downloader from the command line."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Download and validate a source dataset."
    )

    parser.add_argument("url")
    parser.add_argument("output", type=Path)

    parser.add_argument(
        "--force",
        action="store_true",
        help="Download again even if the file already exists.",
    )

    args = parser.parse_args()

    metadata = download_file(
        args.url,
        args.output,
        force=args.force,
    )

    save_metadata(metadata, args.output)

    logger.info("SHA-256: %s", metadata["sha256"])


if __name__ == "__main__":
    main()
