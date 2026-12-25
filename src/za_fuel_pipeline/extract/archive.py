from pathlib import Path
from zipfile import BadZipFile, ZipFile, is_zipfile


def validate_zip(file_path: Path) -> None:
    """Validate the structure and integrity of a ZIP archive.

    Raises:
        FileNotFoundError: If the archive does not exist.
        ValueError: If the archive is invalid, empty or corrupted.
    """
    if not file_path.is_file():
        raise FileNotFoundError(f"ZIP archive not found: {file_path}")

    if not is_zipfile(file_path):
        raise ValueError(f"Invalid ZIP archive: {file_path}")

    try:
        with ZipFile(file_path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]

            if not members:
                raise ValueError(f"ZIP archive contains no files: {file_path}")

            invalid_member = archive.testzip()

            if invalid_member is not None:
                raise ValueError(f"Corrupted ZIP archive member: {invalid_member}")

    except (BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError(f"Unable to validate ZIP archive: {file_path}") from exc
