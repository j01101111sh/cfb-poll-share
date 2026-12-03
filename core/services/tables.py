"""Data structures behind the ``data_table`` template partial.

Templates cannot look values up by a variable key, so views describe a table
as columns plus rows of values, and ``build_table`` pairs each value with its
column before the template sees it.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class Column:
    """A table column: its heading and whether it holds numbers.

    Numeric columns are right-aligned with tabular figures so digits line up.
    """

    label: str
    numeric: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class Cell:
    """One value in a row, with its column's alignment."""

    value: object
    numeric: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Table:
    """Everything the ``data_table`` partial renders.

    ``caption`` names the table for screen readers and labels its scroll
    region. ``empty_title`` and ``empty_message`` fill the empty state shown
    when there are no rows.
    """

    caption: str
    columns: tuple[Column, ...]
    rows: tuple[tuple[Cell, ...], ...]
    empty_title: str = "Nothing to show"
    empty_message: str = ""


def build_table(
    *,
    caption: str,
    columns: Sequence[Column],
    rows: Iterable[Sequence[object]],
    empty_title: str = "Nothing to show",
    empty_message: str = "",
) -> Table:
    """Pair each row value with its column and return a ``Table``.

    Raises:
        ValueError: If a row does not have exactly one value per column.
    """
    built: list[tuple[Cell, ...]] = []
    for index, row in enumerate(rows):
        if len(row) != len(columns):
            raise ValueError(
                f"row {index} has {len(row)} values for {len(columns)} columns"
            )
        built.append(
            tuple(
                Cell(value=value, numeric=column.numeric)
                for column, value in zip(columns, row, strict=True)
            )
        )
    return Table(
        caption=caption,
        columns=tuple(columns),
        rows=tuple(built),
        empty_title=empty_title,
        empty_message=empty_message,
    )
