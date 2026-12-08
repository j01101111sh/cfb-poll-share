"""Write an ``ExportTable`` as an Excel workbook (E11-08).

Unlike the CSV and JSON exports an ``.xlsx`` file is a zip archive that cannot
be written a row at a time, so the workbook is built in memory. That is only
safe for a table with a known small bound; the ranking export has at most one
row per team (a few hundred).

Cells are written with the explicit ``write_string`` / ``write_number`` calls,
never the guessing ``write``, so a text cell that starts with ``=``, ``+``,
``-`` or ``@`` is stored as a string and can never run as a formula.
"""

import io
import logging
from decimal import Decimal

import xlsxwriter
from django.http import HttpResponse
from django.http.response import HttpResponseBase

from core.services.export_stream import (
    Cell,
    ExportFormat,
    ExportTable,
    as_download,
    export_filename,
)

logger = logging.getLogger(__name__)

# Excel's limit on a worksheet name.
_MAX_SHEET_NAME = 31
# Column widths stay within these bounds, in characters.
_MIN_WIDTH = 6
_MAX_WIDTH = 50


def _sheet_name(entity: str) -> str:
    """Return a worksheet name from ``entity``: no characters Excel forbids."""
    cleaned = "".join("-" if c in "[]:*?/\\" else c for c in entity)
    return cleaned[:_MAX_SHEET_NAME] or "Export"


def _text(cell: Cell) -> str:
    """Return ``cell`` as the text a person would see, for sizing a column."""
    return "" if cell is None else str(cell)


def build_workbook(table: ExportTable) -> bytes:
    """Return ``table`` as one sheet: a bold frozen header row, then its rows.

    Numbers stay numbers, missing values are blank cells and text is always
    written as a string. Column widths fit the longest value, within bounds.
    """
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    sheet = workbook.add_worksheet(_sheet_name(table.entity))
    header = workbook.add_format({"bold": True})
    widths = [len(name) for name in table.columns]
    for column, name in enumerate(table.columns):
        sheet.write_string(0, column, name, header)
    count = 0
    for count, row in enumerate(table.rows, start=1):
        for column, cell in enumerate(row):
            if cell is None:
                continue
            if isinstance(cell, bool):
                sheet.write_boolean(count, column, cell)
            elif isinstance(cell, int | float | Decimal):
                sheet.write_number(count, column, float(cell))
            else:
                sheet.write_string(count, column, cell)
            widths[column] = max(widths[column], len(_text(cell)))
    for column, width in enumerate(widths):
        sheet.set_column(column, column, min(max(width + 2, _MIN_WIDTH), _MAX_WIDTH))
    sheet.freeze_panes(1, 0)
    workbook.close()
    logger.info("Built workbook %s: %d rows", table.entity, count)
    return buffer.getvalue()


def xlsx_response(table: ExportTable) -> HttpResponseBase:
    """Return ``table`` as a downloadable ``.xlsx`` response."""
    response = HttpResponse(
        build_workbook(table), content_type=ExportFormat.XLSX.content_type
    )
    name = export_filename(table.entity, table.season, ExportFormat.XLSX)
    return as_download(response, name)
