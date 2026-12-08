"""Tests for the Excel workbook writer (E11-08)."""

import io
import re
import zipfile
from decimal import Decimal

from core.services.export_stream import ExportTable
from core.services.export_xlsx import build_workbook


def _parts(data: bytes) -> dict[str, str]:
    """Return the text of each XML part of the workbook, by archive path."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            name: archive.read(name).decode()
            for name in archive.namelist()
            if name.endswith(".xml")
        }


def _table(rows: list[tuple[object, ...]]) -> ExportTable:
    """Return a two-column table of ``rows``."""
    return ExportTable(
        entity="demo",
        season=2031,
        columns=("name", "value"),
        rows=rows,  # ty: ignore[invalid-argument-type]  # test rows mix cell types
    )


def test_numbers_stay_numbers_and_text_is_a_shared_string() -> None:
    """A number is a numeric cell; text and the header are string cells."""
    parts = _parts(build_workbook(_table([("Alpha", 1.5), ("Bravo", Decimal("2.25"))])))
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert '<c r="B2"><v>1.5</v></c>' in sheet or re.search(
        r'<c r="B2"[^>]*><v>1.5</v></c>', sheet
    )
    assert re.search(r'<c r="B3"[^>]*><v>2.25</v></c>', sheet)
    assert re.search(r'<c r="A2"[^>]*t="s"', sheet)
    assert "Alpha" in parts["xl/sharedStrings.xml"]


def test_formula_text_is_stored_as_a_string_never_a_formula() -> None:
    """Text starting with =, +, - or @ has no formula element and is a string."""
    nasty = ["=SUM(1,2)", "+1+1", "-2+3", "@SUM(1)"]
    parts = _parts(build_workbook(_table([(text, 1) for text in nasty])))
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert "<f>" not in sheet
    strings = parts["xl/sharedStrings.xml"]
    for text in nasty:
        assert text in strings
    # Every text cell in column A is a string cell (t="s").
    assert len(re.findall(r'<c r="A[2-5]"[^>]*t="s"', sheet)) == 4


def test_header_is_frozen_and_missing_values_are_blank() -> None:
    """The first row is frozen; a None cell is not written at all."""
    parts = _parts(build_workbook(_table([("Alpha", None)])))
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert 'state="frozen"' in sheet
    assert 'r="B2"' not in sheet


def test_column_width_fits_the_longest_value_within_bounds() -> None:
    """A long name widens its column, up to the cap."""
    parts = _parts(build_workbook(_table([("A" * 200, 1)])))
    widths = re.findall(
        r'<col min="1" max="1" width="([\d.]+)"', parts["xl/worksheets/sheet1.xml"]
    )
    assert float(widths[0]) <= 50.8


def test_sheet_name_drops_forbidden_characters() -> None:
    """Excel forbids some characters and long sheet names."""
    table = ExportTable(entity="a/b:" + "x" * 40, season=None, columns=("c",), rows=[])
    parts = _parts(build_workbook(table))
    name = re.search(r'<sheet name="([^"]+)"', parts["xl/workbook.xml"])
    assert name is not None
    assert len(name.group(1)) <= 31
    assert "/" not in name.group(1)
    assert ":" not in name.group(1)
