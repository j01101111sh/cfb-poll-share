"""Tests for the player leaderboard page service: tabs, positions and links."""

import json
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from django.http import HttpRequest, HttpResponse
from django.test import override_settings
from django.urls import include, path
from django.utils.html import strip_tags

from stats import urls as stats_urls
from stats.models import PlayerSeason, StatDefinition, StatEntity
from stats.services.leaderboard_tabs import PLAYER_TABS, POSITION_TABS, get_player_tab
from stats.services.player_leaderboard_page import (
    build_player_leaderboard,
)
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
)

SEED = Path(__file__).parents[1] / "data" / "stat_definitions.json"
YEAR = 2025
PASSING = PLAYER_TABS[0]
RECEIVING = PLAYER_TABS[2]


def _stat(key: str, **extra: object) -> StatDefinition:
    """Create a player stat definition with ``key``."""
    return StatDefinitionFactory.create(
        key=key,
        entity=StatEntity.PLAYER,
        label=f"Label {key}",
        short_label=key[-6:],
        source_endpoint="stats/player/season",
        source_field=key,
        **extra,
    )


def _player(
    name: str, position: str, school: str, season_year: int = YEAR
) -> PlayerSeason:
    """Create a player season for ``name`` on ``school`` and return it."""
    season = SeasonFactory.create(year=season_year)
    team_season = TeamSeasonFactory.create(
        season=season, team=TeamFactory.create(school=school)
    )
    return PlayerSeasonFactory.create(
        player=PlayerFactory.create(name=name),
        team_season=team_season,
        position=position,
    )


def test_every_tab_stat_is_a_seeded_player_stat() -> None:
    """Each listed key exists in the seed as a live, stored player stat."""
    seeded = {
        d["key"]: d
        for d in json.loads(SEED.read_text())["definitions"]
        if d["entity"] == "player"
    }
    for tab in PLAYER_TABS:
        assert len(set(tab.stat_keys)) == len(tab.stat_keys)
        for key in tab.stat_keys:
            assert key in seeded, key
            assert not seeded[key]["deprecated"], key


def test_position_picks_the_starting_tab_unless_the_url_names_one() -> None:
    """A quarterback starts on passing; an explicit category wins."""
    assert get_player_tab(None, "QB").slug == "passing"
    assert get_player_tab(None, "WR").slug == "receiving"
    assert get_player_tab(None, "K").slug == "kicking"
    assert get_player_tab("rushing", "QB").slug == "rushing"
    assert get_player_tab("nonsense", None) is PLAYER_TABS[0]
    assert get_player_tab(None, "XX") is PLAYER_TABS[0]
    slugs = {tab.slug for tab in PLAYER_TABS}
    assert set(POSITION_TABS.values()) <= slugs


@pytest.mark.django_db
class TestBuild:
    """Page building against real rows."""

    def _data(self) -> None:
        """Create a QB, an RB and a WR with passing and receiving yards."""
        passing = _stat(PASSING.headline[0], decimals=0)
        receiving = _stat(RECEIVING.headline[0], decimals=0)
        for name, pos, school, stat, value in [
            ("Quinn QB", "QB", "Alpha", passing, 3000),
            ("Rex QB", "QB", "Bravo", passing, 2000),
            ("Wes WR", "WR", "Alpha", receiving, 1100),
        ]:
            PlayerSeasonStatFactory.create(
                player_season=_player(name, pos, school),
                stat_definition=stat,
                value=value,
            )

    def test_defaults_to_passing_and_ranks(self) -> None:
        """With no params the first tab ranks players by its first stat."""
        self._data()
        board = build_player_leaderboard({})
        assert board.title == "Player leaderboards"
        assert board.table is not None
        assert [strip_tags(str(r[1].value)) for r in board.table.rows] == [
            "Quinn QB",
            "Rex QB",
        ]
        # The team name links to its profile now that the page exists.
        teams = [str(r[2].value) for r in board.table.rows]
        assert ["Alpha" in teams[0], "Bravo" in teams[1]] == [True, True]
        assert all('href="/teams/' in t for t in teams)
        assert [r[0].value for r in board.table.rows] == [1, 2]

    def test_position_filter_sets_the_default_tab(self) -> None:
        """Choosing WR with no category lands on receiving and only WRs."""
        self._data()
        board = build_player_leaderboard({"position": "WR"})
        assert board.table is not None
        assert [strip_tags(str(r[1].value)) for r in board.table.rows] == ["Wes WR"]
        assert next(t for t in board.tabs if t.current).label == "Receiving"

    def test_explicit_category_beats_the_position_default(self) -> None:
        """A named category stays; the position still filters the rows."""
        self._data()
        board = build_player_leaderboard({"position": "QB", "category": "receiving"})
        assert next(t for t in board.tabs if t.current).label == "Receiving"
        assert board.table is None or board.total == 0

    def test_position_choices_come_from_the_season_data(self) -> None:
        """The position field lists only positions that have stats."""
        self._data()
        board = build_player_leaderboard({})
        choices = [
            value for value, _ in cast(Any, board.form.fields["position"]).choices
        ]
        assert choices == ["", "QB", "WR"]

    def test_unknown_position_is_ignored(self) -> None:
        """A hand-edited position shows everyone instead of nobody."""
        self._data()
        board = build_player_leaderboard({"position": "ZZ"})
        assert board.total == 2

    def test_applying_the_bar_keeps_the_automatic_tab(self) -> None:
        """The hidden category stays empty unless the URL named one."""
        self._data()
        assert (
            build_player_leaderboard({"position": "WR"}).form.initial["category"] == ""
        )
        named = build_player_leaderboard({"category": "rushing"})
        assert named.form.initial["category"] == "rushing"

    def test_minimum_qualifier_hides_and_shows_small_samples(self) -> None:
        """A stat with a sample basis ranks only qualified players unless asked."""
        stat = _stat(
            "player.passing_yards_per_attempt",
            sample_basis="pass_attempts",
            default_qualifier_minimum=100,
        )
        attempts = _stat("player.passing_attempts")
        for name, ypa, att in [("Big", 9, 300), ("Small", 12, 5)]:
            ps = _player(name, "QB", "Alpha")
            PlayerSeasonStatFactory.create(
                player_season=ps, stat_definition=stat, value=ypa
            )
            PlayerSeasonStatFactory.create(
                player_season=ps, stat_definition=attempts, value=att
            )
        params = {"stat": stat.key}
        board = build_player_leaderboard(params)
        assert board.table is not None
        assert [strip_tags(str(r[1].value)) for r in board.table.rows] == ["Big"]
        assert "Only players with at least 100 pass attempts" in board.qualifier_note
        everyone = build_player_leaderboard({**params, "show_all": "on"})
        assert everyone.table is not None
        names = [strip_tags(str(r[1].value)) for r in everyone.table.rows]
        assert names == ["Big", "Small"]
        assert everyone.table.rows[1][0].value == "—"
        assert "minimum" in everyone.form.fields

    def test_stat_without_a_sample_basis_has_no_minimum_fields(self) -> None:
        """Counting stats offer no minimum."""
        self._data()
        form = build_player_leaderboard({}).form
        assert "minimum" not in form.fields

    def test_column_choice_applies_to_players(self) -> None:
        """``cols`` picks the row stats on the player board too."""
        self._data()
        _stat(PASSING.headline[1], decimals=0)
        board = build_player_leaderboard({"cols": PASSING.headline[1]})
        assert board.column_picker is not None
        assert board.column_picker.customised
        assert board.form.initial["cols"] == (
            f"{PASSING.headline[0]},{PASSING.headline[1]}"
        )
        assert all("cols=" not in tab.href for tab in board.tabs)

    def test_no_data_gives_no_table(self) -> None:
        """An empty warehouse renders the empty state."""
        board = build_player_leaderboard({})
        assert board.table is None
        assert board.empty_title == "No player stats yet"

    def test_player_names_link_to_their_profile(self) -> None:
        """Now that the player profile is routed, each name links to it."""
        self._data()
        board = build_player_leaderboard({})
        assert board.table is not None
        assert 'href="/players/' in str(board.table.rows[0][1].value)


def _profile(request: HttpRequest, pk: int) -> HttpResponse:
    """Placeholder profile view; the link test only reverses its URL."""
    return HttpResponse(status=204)


@pytest.mark.django_db
def test_rows_link_to_profiles_when_the_routes_exist() -> None:
    """Player and team names become links once ``stats:*-profile`` resolve."""
    stat = _stat(PASSING.headline[0])
    ps = _player("Quinn QB", "QB", "Alpha")
    PlayerSeasonStatFactory.create(player_season=ps, stat_definition=stat, value=5)
    profile_routes = [
        path("teams/<int:pk>/", _profile, name="team-profile"),
        path("players/<int:pk>/", _profile, name="player-profile"),
    ]
    urlconf = ModuleType("profile_urls")
    urlconf.__dict__.update(
        urlpatterns=[
            path("", include(([*stats_urls.urlpatterns, *profile_routes], "stats")))
        ]
    )
    with override_settings(ROOT_URLCONF=urlconf):
        board = build_player_leaderboard({})
    assert board.table is not None
    row = board.table.rows[0]
    assert f'href="/players/{ps.player_id}/"' in str(row[1].value)
    assert f'href="/teams/{ps.team_season.team_id}/"' in str(row[2].value)
