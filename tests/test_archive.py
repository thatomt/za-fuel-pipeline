from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

import pytest

from za_fuel_pipeline.extract.archive import validate_zip


def test_validate_valid_zip(tmp_path: Path) -> None:
    path = tmp_path / "valid.zip"

    with ZipFile(path, "w") as archive:
        archive.writestr("data.csv", "year,value\n2025,100")

    validate_zip(path)


def test_validate_missing_zip(tmp_path: Path) -> None:
    path = tmp_path / "missing.zip"

    with pytest.raises(
        FileNotFoundError,
        match="ZIP archive not found",
    ):
        validate_zip(path)


def test_validate_invalid_zip(tmp_path: Path) -> None:
    path = tmp_path / "invalid.zip"
    path.write_bytes(b"This is not a ZIP archive.")

    with pytest.raises(
        ValueError,
        match="Invalid ZIP archive",
    ):
        validate_zip(path)


def test_validate_html_response(tmp_path: Path) -> None:
    path = tmp_path / "download.zip"

    path.write_bytes(b"<html><body>Request unsuccessful.</body></html>")

    with pytest.raises(
        ValueError,
        match="Invalid ZIP archive",
    ):
        validate_zip(path)


def test_validate_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.zip"
    path.touch()

    with pytest.raises(
        ValueError,
        match="Invalid ZIP archive",
    ):
        validate_zip(path)


def test_validate_empty_archive(tmp_path: Path) -> None:
    path = tmp_path / "empty_archive.zip"

    with ZipFile(path, "w"):
        pass

    with pytest.raises(
        ValueError,
        match="ZIP archive contains no files",
    ):
        validate_zip(path)


def test_validate_directory_only_archive(
    tmp_path: Path,
) -> None:
    path = tmp_path / "directories.zip"

    with ZipFile(path, "w") as archive:
        archive.writestr("folder/", "")

    with pytest.raises(
        ValueError,
        match="ZIP archive contains no files",
    ):
        validate_zip(path)


def test_validate_multiple_members(tmp_path: Path) -> None:
    path = tmp_path / "multiple.zip"

    with ZipFile(path, "w") as archive:
        archive.writestr("first.csv", "a,b\n1,2")
        archive.writestr("second.csv", "a,b\n3,4")

    validate_zip(path)


def test_validate_temporary_archive(tmp_path: Path) -> None:
    path = tmp_path / "download.zip.part"

    with ZipFile(path, "w") as archive:
        archive.writestr("data.csv", "year,value\n2025,100")

    validate_zip(path)


def test_validate_corrupted_member(tmp_path: Path) -> None:
    path = tmp_path / "corrupted.zip"

    original_content = b"ORIGINAL_DATA_12345"
    corrupted_content = b"CORRUPTED_DATA_1234"

    with ZipFile(
        path,
        "w",
        compression=ZIP_STORED,
    ) as archive:
        archive.writestr("data.txt", original_content)

    content = path.read_bytes()

    assert original_content in content

    path.write_bytes(
        content.replace(
            original_content,
            corrupted_content,
            1,
        )
    )

    with pytest.raises(
        ValueError,
        match="Corrupted ZIP archive member",
    ):
        validate_zip(path)
