"""Data structures behind the ``data_table`` template partial.

Templates cannot look values up by a variable key, so views describe a table
as columns plus rows of values, and ``build_table`` pairs each value with its
column before the template sees it.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html import unescape
from typing import Literal

from django.utils.html import strip_tags

# Frozen columns are laid out at fixed widths so the second can stick right
# after the first; the widths live in the template and stylesheet.
MAX_FROZEN_COLUMNS = 2

SortDirection = Literal["ascending", "descending"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Column:
    """A table column: its heading and whether it holds numbers.

    Numeric columns are right-aligned with tabular figures so digits line up.

    ``frozen`` columns (at most two, and they must come first) stay in view
    while the rest scrolls sideways. ``secondary`` columns are left out of the
    row and shown in its expandable drawer instead. ``sort_href`` makes the
    heading a link to the sorted view, and ``sort_direction`` marks the column
    the table is currently sorted by.
    """

    label: str
    numeric: bool = False
    frozen: bool = False
    secondary: bool = False
    sort_href: str | None = None
    sort_direction: SortDirection | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Cell:
    """One value in a row, with the layout flags of its column.

    ``label`` is only set on secondary cells, which the drawer shows next to
    their value. ``frozen_index`` is the cell's place among the frozen columns,
    and ``toggle`` marks the cell that holds the drawer button.
    """

    value: object
    numeric: bool
    label: str = ""
    secondary: bool = False
    frozen_index: int | None = None
    toggle: bool = False

    @property
    def plain_text(self) -> str:
        """Return the value without markup, for use in an attribute such as aria-label."""
        return unescape(strip_tags(str(self.value)))


@dataclass(frozen=True, slots=True, kw_only=True)
class Table:
    """Everything the ``data_table`` partial renders.

    ``caption`` names the table for screen readers and labels its scroll
    region. ``empty_title`` and ``empty_message`` fill the empty state shown
    when there are no rows. ``table_id`` prefixes the ids of the drawer rows,
    so it must be unique on the page.
    """

    caption: str
    columns: tuple[Column, ...]
    rows: tuple[tuple[Cell, ...], ...]
    empty_title: str = "Nothing to show"
    empty_message: str = ""
    table_id: str = "table"

    @property
    def primary_columns(self) -> tuple[Column, ...]:
        """Return the columns that appear in every row, not in the drawer."""
        return tuple(column for column in self.columns if not column.secondary)

    @property
    def has_drawer(self) -> bool:
        """Return whether any column moves into the row drawer."""
        return any(column.secondary for column in self.columns)


def build_table(
    *,
    caption: str,
    columns: Sequence[Column],
    rows: Iterable[Sequence[object]],
    empty_title: str = "Nothing to show",
    empty_message: str = "",
    table_id: str = "table",
) -> Table:
    """Pair each row value with its column and return a ``Table``.

    The drawer button goes in the last frozen column, or the first primary column
    when none is frozen.

    Raises:
        ValueError: If a row does not have exactly one value per column, or
            the frozen columns are not the first one or two primary columns.
    """
    _check_layout(columns)
    has_drawer = any(column.secondary for column in columns)
    frozen = [i for i, column in enumerate(columns) if column.frozen]
    first_primary = next((i for i, c in enumerate(columns) if not c.secondary), 0)
    toggle_index = frozen[-1] if frozen else first_primary
    built: list[tuple[Cell, ...]] = []
    for index, row in enumerate(rows):
        if len(row) != len(columns):
            raise ValueError(
                f"row {index} has {len(row)} values for {len(columns)} columns"
            )
        built.append(
            tuple(
                Cell(
                    value=value,
                    numeric=column.numeric,
                    label=column.label if column.secondary else "",
                    secondary=column.secondary,
                    frozen_index=frozen.index(i) if column.frozen else None,
                    toggle=has_drawer and i == toggle_index,
                )
                for i, (column, value) in enumerate(zip(columns, row, strict=True))
            )
        )
    return Table(
        caption=caption,
        columns=tuple(columns),
        rows=tuple(built),
        empty_title=empty_title,
        empty_message=empty_message,
        table_id=table_id,
    )


def _check_layout(columns: Sequence[Column]) -> None:
    """Reject frozen or secondary column mixes the layout cannot draw."""
    frozen = [i for i, column in enumerate(columns) if column.frozen]
    if len(frozen) > MAX_FROZEN_COLUMNS:
        raise ValueError(f"at most {MAX_FROZEN_COLUMNS} columns can be frozen")
    if frozen != list(range(len(frozen))):
        raise ValueError("frozen columns must be the first columns")
    if any(columns[i].secondary for i in frozen):
        raise ValueError("a frozen column cannot be secondary")
