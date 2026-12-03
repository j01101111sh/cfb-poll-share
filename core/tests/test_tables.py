"""Tests for the data structures behind the ``data_table`` partial."""

import pytest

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
