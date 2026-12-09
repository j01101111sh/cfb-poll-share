"""Find and read exporter CSVs from folders, ``.csv`` files and ``.zip`` archives."""

import csv
import logging
import shutil
import tempfile
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from stats.services.exporter_import.datasets import (
    Dataset,
    detect,
    missing_columns,
    normalize,
)
from stats.services.exporter_import.errors import ExporterImportError
from stats.services.snapshot_fetch import extract
from stats.services.snapshot_source import SnapshotError

logger = logging.getLogger(__name__)

# One row, keyed by the normalised header (see ``datasets.normalize``).
type Row = dict[str, str]


@dataclass(frozen=True, slots=True)
class ExporterFile:
    """One recognised CSV: its dataset, original headers and rows."""

    name: str
    dataset: Dataset
    # The headers as the file spells them; the advanced stats need the spaces.
    headers: tuple[str, ...]
    rows: tuple[Row, ...]


@dataclass(slots=True)
class ReadResult:
    """Everything read from the sources, or why a file was refused."""

    files: list[ExporterFile] = field(default_factory=list)
    # One message per refused file, naming the file.
    problems: list[str] = field(default_factory=list)


def _csv_paths(root: Path) -> list[Path]:
    """Return the ``.csv`` files in ``root`` (recursively), skipping hidden ones."""
    return sorted(
        path
        for path in root.rglob("*.csv")
        if path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
        and "__MACOSX" not in path.parts
    )


@contextmanager
def open_sources(locations: Sequence[str]) -> Generator[list[Path]]:
    """Yield the CSV paths found at ``locations``.

    Each location is a folder, a ``.csv`` file or a ``.zip``. Archives are
    unpacked into a temporary folder (names that leave it are refused) that is
    removed on exit.

    Raises:
        ExporterImportError: If a location is missing, is not a folder, CSV or
            zip, is an unsafe archive, or no CSV is found at all.
    """
    work = Path(tempfile.mkdtemp(prefix="cfb-exporter-"))
    try:
        found: list[Path] = []
        for index, location in enumerate(locations):
            path = Path(location).expanduser()
            if path.is_dir():
                found.extend(_csv_paths(path))
            elif path.is_file() and path.suffix.lower() == ".csv":
                found.append(path)
            elif path.is_file():
                target = work / f"archive-{index}"
                target.mkdir()
                try:
                    extract(path, target)
                except (SnapshotError, OSError, ValueError) as error:
                    raise ExporterImportError(
                        f"{path.name}: cannot unpack ({error})"
                    ) from error
                found.extend(_csv_paths(target))
            else:
                raise ExporterImportError(f"{location} does not exist")
        if not found:
            raise ExporterImportError("No .csv files found in the given sources")
        yield found
    finally:
        shutil.rmtree(work, ignore_errors=True)


def read_files(paths: Sequence[Path]) -> ReadResult:
    """Read and recognise ``paths`` by their header rows.

    A file is refused, with its name in the message, when it is empty, has no
    recognisable dataset, or is missing columns the dataset needs. Refused files
    are never half-imported: the caller decides what to do with ``problems``.
    """
    result = ReadResult()
    for path in paths:
        try:
            with path.open(newline="", encoding="utf-8-sig") as handle:
                reader = csv.reader(handle)
                headers = next(reader, None)
                if headers is None or not any(cell.strip() for cell in headers):
                    result.problems.append(f"{path.name}: the file is empty")
                    continue
                headers = [header.strip() for header in headers]
                spec = detect(headers)
                if spec is None:
                    shown = ", ".join(headers[:8]) + (
                        ", ..." if len(headers) > 8 else ""
                    )
                    result.problems.append(
                        f"{path.name}: not a recognised exporter dataset "
                        f"(columns: {shown})"
                    )
                    continue
                missing = missing_columns(spec, headers)
                if missing:
                    result.problems.append(
                        f"{path.name}: looks like {spec.label} but is missing "
                        f"columns: {', '.join(missing)}"
                    )
                    continue
                keys = [normalize(header) for header in headers]
                rows = tuple(
                    dict(zip(keys, (cell.strip() for cell in row), strict=False))
                    for row in reader
                    if any(cell.strip() for cell in row)
                )
        except (OSError, UnicodeDecodeError, csv.Error) as error:
            result.problems.append(f"{path.name}: cannot read it ({error})")
            continue
        logger.info("Read %s as %s: %d rows", path.name, spec.dataset, len(rows))
        result.files.append(ExporterFile(path.name, spec.dataset, tuple(headers), rows))
    return result
