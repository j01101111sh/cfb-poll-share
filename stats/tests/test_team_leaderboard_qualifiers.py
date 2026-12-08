"""Tests for minimum samples on the team leaderboard page."""

import pytest
from django.utils.html import strip_tags

from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

PARAMS = {"category": "efficiency"}


def _setup() -> None:
    """Create a rate stat with a 6 game minimum and three teams, one below it."""
    rate = StatDefinitionFactory.create(
        key="team.off_ppa",
        source_field="ppa",
        sample_basis="games",
        default_qualifier_minimum=6,
        is_rate=True,
    )
    games = StatDefinitionFactory.create(key="team.games", source_field="games")
    StatDefinitionFactory.create(key="team.def_ppa", source_field="dppa")
    season = SeasonFactory.create(year=2025)
    for school, value, played in [
        ("Alpha", 0.3, 12),
        ("Bravo", 0.9, 2),
        ("Cee", 0.1, 12),
    ]:
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=rate, value=value)
        TeamSeasonStatFactory.create(
            team_season=ts, stat_definition=games, value=played
        )


def test_default_minimum_leaves_out_small_samples() -> None:
    """Bravo has the best value but only 2 games, so it is not ranked."""
    _setup()
    board = build_team_leaderboard(PARAMS)
    assert board.table is not None
    assert [strip_tags(str(r[1].value)) for r in board.table.rows] == ["Alpha", "Cee"]
    assert "at least 6 games" in board.qualifier_note


def test_show_all_lists_unqualified_last_with_dashes() -> None:
    """The toggle adds Bravo after the ranked rows, with no rank or percentile."""
    _setup()
    board = build_team_leaderboard({**PARAMS, "show_all": "on"})
    assert board.table is not None
    rows = board.table.rows
    assert [strip_tags(str(r[1].value)) for r in rows] == ["Alpha", "Cee", "Bravo"]
    assert [r[0].value for r in rows] == [1, 2, "—"]
    assert "unranked" in board.qualifier_note


def test_minimum_zero_turns_the_minimum_off_and_keeps_the_field() -> None:
    """A user minimum overrides the default; 0 ranks everyone and the field stays."""
    _setup()
    board = build_team_leaderboard({**PARAMS, "minimum": "0"})
    assert board.table is not None
    assert board.total == 3
    assert "minimum" in board.form.fields
    assert board.qualifier_note == ""


def test_bad_minimum_is_ignored() -> None:
    """A negative or non-numeric minimum falls back to the default."""
    _setup()
    for value in ("-4", "lots"):
        board = build_team_leaderboard({**PARAMS, "minimum": value})
        assert board.total == 2


def test_stat_without_a_sample_basis_has_no_minimum_fields() -> None:
    """Sorting by a stat with no basis hides the minimum controls."""
    _setup()
    board = build_team_leaderboard({**PARAMS, "stat": "team.def_ppa"})
    assert "minimum" not in board.form.fields
    assert "show_all" not in board.form.fields


def test_rate_stat_shows_scaled_default_as_placeholder() -> None:
    """The input's placeholder is the default scaled to the season so far."""
    _setup()
    board = build_team_leaderboard(PARAMS)
    assert board.form.fields["minimum"].widget.attrs["placeholder"] == "6"
    assert board.form.fields["minimum"].label == "Minimum games"
