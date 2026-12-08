"""Stream a table of rows to the browser as CSV, JSON or NDJSON (E11-05).

Nothing here holds the whole table: ``rows`` is any iterable, usually a
queryset's ``iterator(chunk_size=...)``, and each row is encoded and yielded
as soon as it arrives, so memory stays flat however long the export is.

* CSV has one header row, then one row per record. A text cell that starts
  with ``=``, ``+``, ``-`` or ``@`` (or a tab or carriage return) gets a
  leading apostrophe so a spreadsheet reads it as text, never as a formula.
  Numbers are written as numbers, so a negative margin stays a number.
* JSON is one array written a record at a time. NDJSON is one object per line.
"""

import csv
import json
import logging
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from django.http import StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.utils.text import slugify

logger = logging.getLogger(__name__)

# Rows read from the database per round trip by exports built on ``iterator``.
CHUNK_SIZE = 500

# A text cell starting with one of these may be run as a formula by a spreadsheet.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

type Cell = str | int | float | Decimal | bool | None


class ExportFormat(StrEnum):
    """The file formats an export can be written in."""

    CSV = "csv"
    JSON = "json"
    NDJSON = "ndjson"
    # Built in memory, so only exports with a known small bound offer it.
    XLSX = "xlsx"

    @property
    def content_type(self) -> str:
        """Return the response media type."""
        return {
            ExportFormat.CSV: "text/csv; charset=utf-8",
            ExportFormat.JSON: "application/json",
            ExportFormat.NDJSON: "application/x-ndjson",
            ExportFormat.XLSX: (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        }[self]


class InvalidExportFormatError(ValueError):
    """Raised when ``?format=`` names a format that does not exist."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportTable:
    """What to export: a name, the columns and a lazy source of rows.

    ``entity`` names the thing in the filename (``team-leaderboard``) and
    ``season`` is None for an export that spans seasons. Each row has one cell
    per column, in order.
    """

    entity: str
    season: int | None
    columns: tuple[str, ...]
    rows: Iterable[Sequence[Cell]]


def parse_format(raw: str | None) -> ExportFormat:
    """Return the format named by ``raw``, CSV when it is empty.

    Raises ``InvalidExportFormatError`` for any other value.
    """
    if raw is None or raw == "":
        return ExportFormat.CSV
    try:
        return ExportFormat(raw.lower())
    except ValueError:
        raise InvalidExportFormatError(f"Unknown export format: {raw!r}.") from None


def safe_cell(value: Cell) -> str | int | float | bool:
    """Return ``value`` as a CSV cell, defusing text that could be a formula."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def json_value(value: Cell) -> str | int | float | bool | None:
    """Return ``value`` as something ``json`` can write; decimals become numbers."""
    if isinstance(value, Decimal):
        return float(value)
    return value


def export_filename(
    entity: str,
    season: int | None,
    fmt: ExportFormat | str,
    now: datetime | None = None,
) -> str:
    """Return ``entity[-season]-YYYYMMDDTHHMMSSZ.ext`` with the time in UTC.

    ``fmt`` is an export format or any other file extension, such as ``md``.
    """
    stamp = (now or timezone.now()).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    parts = [slugify(entity) or "export"]
    if season is not None:
        parts.append(str(season))
    parts.append(stamp)
    extension = fmt.value if isinstance(fmt, ExportFormat) else fmt
    return f"{'-'.join(parts)}.{extension}"


class _Echo:
    """A write-only file whose ``write`` hands the text straight back.

    ``csv.writer`` needs a file; returning the text lets a generator yield each
    encoded row instead of buffering them.
    """

    def write(self, value: str) -> str:
        """Return ``value`` unchanged."""
        return value


def _csv_chunks(table: ExportTable) -> Iterator[str]:
    """Yield the header, then each row as one CSV line."""
    writer = csv.writer(_Echo(), lineterminator="\r\n")
    yield str(writer.writerow(table.columns))
    for row in table.rows:
        yield str(writer.writerow([safe_cell(cell) for cell in row]))


def _record(columns: tuple[str, ...], row: Sequence[Cell]) -> str:
    """Return one row as a compact JSON object keyed by column."""
    return json.dumps(
        {c: json_value(v) for c, v in zip(columns, row, strict=True)},
        separators=(",", ":"),
    )


def _json_chunks(table: ExportTable) -> Iterator[str]:
    """Yield one JSON array, a record at a time."""
    yield "["
    for index, row in enumerate(table.rows):
        yield ("\n" if index == 0 else ",\n") + _record(table.columns, row)
    yield "\n]\n"


def _ndjson_chunks(table: ExportTable) -> Iterator[str]:
    """Yield one JSON object per line."""
    for row in table.rows:
        yield _record(table.columns, row) + "\n"


def _encoded(chunks: Iterator[str], name: str) -> Iterator[bytes]:
    """Encode ``chunks`` as UTF-8 and log how many were sent when the stream ends."""
    sent = 0
    for chunk in chunks:
        sent += 1
        yield chunk.encode()
    logger.info("Export %s finished: %d chunks sent", name, sent)


def as_download[R: HttpResponseBase](response: R, name: str) -> R:
    """Mark ``response`` as a download called ``name`` that no cache may keep."""
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    # Exports are per-member data: never let a shared cache keep one.
    add_never_cache_headers(response)
    return response


def stream_export(table: ExportTable, fmt: ExportFormat) -> StreamingHttpResponse:
    """Return ``table`` as a downloadable streaming response in ``fmt``."""
    if fmt is ExportFormat.XLSX:
        raise ValueError("An Excel workbook is not streamed; use xlsx_response.")
    chunks = {
        ExportFormat.CSV: _csv_chunks,
        ExportFormat.JSON: _json_chunks,
        ExportFormat.NDJSON: _ndjson_chunks,
    }[fmt](table)
    name = export_filename(table.entity, table.season, fmt)
    response = StreamingHttpResponse(
        _encoded(chunks, name), content_type=fmt.content_type
    )
    return as_download(response, name)
