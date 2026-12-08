"""Tests for the data structures behind the ``data_table`` partial."""

import pytest
from django.utils.html import format_html

from core.services.tables import Cell, Column, build_table

COLUMNS = (Column(label="Team"), Column(label="Wins", numeric=True))


def test_build_table_pairs_values_with_column_alignment() -> None:
    """Each value carries its column's numeric flag."""
    table = build_table(caption="Teams", columns=COLUMNS, rows=[("Ashford", 9)])
    assert table.rows == (
        (Cell(value="Ashford", numeric=False), Cell(value=9, numeric=True)),
    )
    assert table.columns == COLUMNS
    assert table.caption == "Teams"


def test_build_table_accepts_no_rows() -> None:
    """An empty table keeps its empty-state text."""
    table = build_table(
        caption="Teams",
        columns=COLUMNS,
        rows=[],
        empty_title="No teams",
        empty_message="Sync first.",
    )
    assert table.rows == ()
    assert (table.empty_title, table.empty_message) == ("No teams", "Sync first.")


def test_build_table_rejects_a_row_of_the_wrong_length() -> None:
    """A row that does not match the columns fails loudly, naming the row."""
    with pytest.raises(ValueError, match="row 1 has 1 values for 2 columns"):
        build_table(caption="Teams", columns=COLUMNS, rows=[("A", 1), ("B",)])


def test_build_table_marks_frozen_secondary_and_toggle_cells() -> None:
    """Frozen cells get their place, secondary cells their label, and the toggle sits in the last frozen cell."""
    table = build_table(
        caption="Teams",
        columns=(
            Column(label="Rank", numeric=True, frozen=True),
            Column(label="Team", frozen=True),
            Column(label="Wins", numeric=True),
            Column(label="Conference", secondary=True),
        ),
        rows=[(1, "Ashford", 9, "East")],
    )
    rank, team, wins, conference = table.rows[0]
    assert (rank.frozen_index, team.frozen_index, wins.frozen_index) == (0, 1, None)
    assert [cell.toggle for cell in table.rows[0]] == [False, True, False, False]
    assert conference.secondary
    assert conference.label == "Conference"
    assert wins.label == ""
    assert table.has_drawer
    assert [column.label for column in table.primary_columns] == [
        "Rank",
        "Team",
        "Wins",
    ]


def test_build_table_without_secondary_columns_has_no_toggle() -> None:
    """A table with no secondary columns has no drawer and no toggle cell."""
    table = build_table(caption="Teams", columns=COLUMNS, rows=[("Ashford", 9)])
    assert not table.has_drawer
    assert not any(cell.toggle for cell in table.rows[0])


def test_toggle_defaults_to_first_primary_column_without_frozen_columns() -> None:
    """With nothing frozen the toggle skips a leading secondary column."""
    table = build_table(
        caption="Teams",
        columns=(Column(label="Conference", secondary=True), Column(label="Team")),
        rows=[("East", "Ashford")],
    )
    assert [cell.toggle for cell in table.rows[0]] == [False, True]


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        (
            (Column(label="A", frozen=True),) * 3,
            "at most 2 columns can be frozen",
        ),
        (
            (Column(label="A"), Column(label="B", frozen=True)),
            "frozen columns must be the first columns",
        ),
        (
            (Column(label="A", frozen=True, secondary=True),),
            "a frozen column cannot be secondary",
        ),
    ],
)
def test_build_table_rejects_unsupported_layouts(
    columns: tuple[Column, ...], message: str
) -> None:
    """Frozen columns must be one or two leading, primary columns."""
    with pytest.raises(ValueError, match=message):
        build_table(caption="Teams", columns=columns, rows=[])


def test_cell_plain_text_strips_markup_and_entities() -> None:
    """A linked value gives clean text for an aria-label, with entities decoded."""
    cell = Cell(value=format_html('<a href="/t/1/">{}</a>', "Texas A&M"), numeric=False)
    assert cell.plain_text == "Texas A&M"
    assert Cell(value=7, numeric=True).plain_text == "7"
