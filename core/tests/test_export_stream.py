"""Tests for the streaming CSV, JSON and NDJSON writer (E11-05)."""

import csv
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from core.services.export_stream import (
    Cell,
    ExportFormat,
    ExportTable,
    InvalidExportFormatError,
    export_filename,
    parse_format,
    safe_cell,
    stream_export,
)
from core.tests.support.exports import read_stream


def _table(rows: list[tuple[Cell, ...]], *, season: int | None = 2025) -> ExportTable:
    """Return a two-column table over ``rows``."""
    return ExportTable(
        entity="Demo Thing", season=season, columns=("a", "b"), rows=rows
    )


def _body(table: ExportTable, fmt: ExportFormat) -> str:
    """Return the whole streamed body of ``table`` in ``fmt`` as text."""
    return read_stream(stream_export(table, fmt))


def test_parse_format_defaults_to_csv_and_rejects_unknown() -> None:
    """No value means CSV, any case is accepted, and junk raises."""
    assert parse_format(None) is ExportFormat.CSV
    assert parse_format("") is ExportFormat.CSV
    assert parse_format("NDJSON") is ExportFormat.NDJSON
    with pytest.raises(InvalidExportFormatError):
        parse_format("xlsx")


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_prefixes_are_escaped_in_csv(prefix: str) -> None:
    """Text that starts like a formula gets a leading apostrophe."""
    text = f"{prefix}cmd|' /C calc'!A0"
    assert safe_cell(text) == "'" + text
    rows = list(csv.reader(io.StringIO(_body(_table([(text, 1)]), ExportFormat.CSV))))
    assert rows[1][0] == "'" + text


def test_numbers_and_plain_text_are_not_altered() -> None:
    """A negative number stays a number; ordinary text is untouched."""
    assert safe_cell(-3.5) == -3.5
    assert safe_cell("Alabama") == "Alabama"
    assert safe_cell(None) == ""
    assert safe_cell(Decimal("-7.0")) == "-7.0"
    body = _body(_table([("x", -3.5), (None, True)]), ExportFormat.CSV)
    assert body.splitlines() == ["a,b", "x,-3.5", ",True"]


def test_json_is_formula_safe_and_keeps_types() -> None:
    """JSON is not escaped (it is not opened in a spreadsheet) and keeps types."""
    body = _body(_table([("=1+1", Decimal("2.5")), (None, False)]), ExportFormat.JSON)
    assert json.loads(body) == [{"a": "=1+1", "b": 2.5}, {"a": None, "b": False}]


def test_json_is_one_array_written_incrementally() -> None:
    """The array opens first, then each record is its own chunk, then it closes."""
    response = stream_export(_table([("x", 1), ("y", 2)]), ExportFormat.JSON)
    chunks = list(response.streaming_content)  # ty: ignore[invalid-argument-type]  # a sync stream
    assert len(chunks) == 4
    assert chunks[0] == b"["
    assert json.loads(b"".join(chunks)) == [{"a": "x", "b": 1}, {"a": "y", "b": 2}]


def test_empty_json_is_an_empty_array() -> None:
    """With no rows the body is still valid JSON."""
    assert json.loads(_body(_table([]), ExportFormat.JSON)) == []
    assert _body(_table([]), ExportFormat.CSV) == "a,b\r\n"
    assert _body(_table([]), ExportFormat.NDJSON) == ""


def test_ndjson_is_one_object_per_line() -> None:
    """Each line parses on its own."""
    lines = _body(_table([("x", 1), ("y", 2)]), ExportFormat.NDJSON).splitlines()
    assert [json.loads(line) for line in lines] == [
        {"a": "x", "b": 1},
        {"a": "y", "b": 2},
    ]


def test_rows_are_read_lazily() -> None:
    """The source is not touched until the response is consumed, one row at a time."""
    pulled: list[int] = []

    def source() -> Iterator[tuple[Cell, ...]]:
        """Record each row as it is pulled."""
        for i in range(3):
            pulled.append(i)
            yield (i, i)

    response = stream_export(
        ExportTable(entity="x", season=None, columns=("a", "b"), rows=source()),
        ExportFormat.CSV,
    )
    assert pulled == []
    stream = iter(response)
    next(stream)  # header
    assert pulled == []
    next(stream)
    assert pulled == [0]


@pytest.mark.parametrize(
    ("fmt", "content_type"),
    [
        (ExportFormat.CSV, "text/csv; charset=utf-8"),
        (ExportFormat.JSON, "application/json"),
        (ExportFormat.NDJSON, "application/x-ndjson"),
    ],
)
def test_headers(fmt: ExportFormat, content_type: str) -> None:
    """Each format has its media type, a download name and no caching."""
    response = stream_export(_table([]), fmt)
    assert response["Content-Type"] == content_type
    assert response["Content-Disposition"].startswith('attachment; filename="')
    assert response["Content-Disposition"].endswith(f'.{fmt.value}"')
    assert "no-store" in response["Cache-Control"]
    assert response.streaming is True


def test_filename_has_entity_season_and_utc_timestamp() -> None:
    """The name is slugged and the time is in UTC, whatever the clock's zone."""
    now = datetime(2025, 9, 6, 20, 5, 9, tzinfo=UTC)
    assert (
        export_filename("Team Leaderboard / PPA", 2025, ExportFormat.CSV, now)
        == "team-leaderboard-ppa-2025-20250906T200509Z.csv"
    )
    assert (
        export_filename("model-x", None, ExportFormat.NDJSON, now)
        == "model-x-20250906T200509Z.ndjson"
    )
