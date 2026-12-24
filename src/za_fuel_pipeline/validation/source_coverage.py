import json
from pathlib import Path

from za_fuel_pipeline.extract.downloader import calculate_checksum
from za_fuel_pipeline.extract.source_registry import (
    DatasetSource,
    load_sources,
)


def get_expected_bronze_files(
    sources: list[DatasetSource],
) -> set[str]:
    """Derive expected extracted filenames from registered sources."""

    expected: set[str] = set()

    for source in sources:
        if source.format != "pdf":
            raise ValueError(f"Unsupported fuel source format: {source.format}")

        filename = Path(source.filename).with_suffix(".json").name

        if filename in expected:
            raise ValueError(f"Duplicate expected Bronze filename: {filename}")

        expected.add(filename)

    return expected


def validate_source_coverage(
    files: list[Path],
    config_path: Path,
) -> list[DatasetSource]:
    """Require Bronze files to match the registered fuel sources."""

    sources = load_sources(
        config_path,
        source_group="fuel_prices",
    )

    expected = get_expected_bronze_files(sources)
    actual = {path.name for path in files}

    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)

    problems: list[str] = []

    if missing:
        problems.append("Missing registered datasets: " + ", ".join(missing))

    if unexpected:
        problems.append("Unexpected Bronze datasets: " + ", ".join(unexpected))

    if len(actual) != len(files):
        problems.append("Duplicate Bronze filenames detected.")

    if problems:
        raise ValueError("Source coverage validation failed: " + "; ".join(problems))

    return sources


def validate_dataset_metadata(
    path: Path,
    source: DatasetSource,
) -> None:
    """Verify extracted dataset metadata against its registered source."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Unable to read Bronze dataset: {path.name}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")

    expected_metadata = {
        "dataset_id": source.id,
        "year": source.year,
        "source_url": source.url,
        "source_file": source.filename,
    }

    for field, expected in expected_metadata.items():
        actual = data.get(field)

        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(
                f"Metadata mismatch in {path.name}: "
                f"{field} expected {expected!r}, "
                f"received {actual!r}"
            )

    pdf_path = path.parent / source.filename

    if not pdf_path.is_file():
        raise FileNotFoundError(f"Original Bronze PDF not found: {pdf_path}")

    actual_checksum = calculate_checksum(pdf_path)
    recorded_checksum = data.get("source_sha256")

    if recorded_checksum != actual_checksum:
        raise ValueError(
            f"Source checksum mismatch in {path.name}: "
            f"expected {recorded_checksum!r}, "
            f"calculated {actual_checksum!r}"
        )


def validate_bronze_sources(
    files: list[Path],
    config_path: Path,
) -> list[DatasetSource]:
    """Verify registered coverage and source metadata integrity."""

    sources = validate_source_coverage(
        files,
        config_path,
    )

    files_by_name = {path.name: path for path in files}

    for source in sources:
        expected_filename = Path(source.filename).with_suffix(".json").name

        validate_dataset_metadata(
            files_by_name[expected_filename],
            source,
        )

    return sources
