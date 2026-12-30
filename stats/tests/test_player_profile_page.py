"""Tests for the player profile service and page (E11-03)."""

from datetime import UTC, datetime, timedelta

import pytest
from django.http import Http404
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import Game, PlayerSeason, Season, StatDefinition, StatEntity
from stats.services.player_profile_page import build_player_profile
from stats.services.profile_links import player_url
from stats.services.team_codes import team_path
from stats.tests.factories import (
    GameFactory,
    PlayerFactory,
    PlayerGameStatFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

KICKOFF = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)
YARDS = "player.passing_yards"
ATTEMPTS = "player.passing_attempts"
PCT = "player.passing_completion_pct"
PARTIAL = {"HX-Request-Type": "partial"}


def _stat(key: str, **fields: object) -> StatDefinition:
    """Create a player stat; ``source_field`` is made unique from the key."""
    return StatDefinitionFactory.create(
        key=key,
        entity=StatEntity.PLAYER,
        source_endpoint="stats/player/season",
        source_field=key.split(".")[1],
        short_label=key.split(".")[1][:20],
        **fields,
    )


@pytest.fixture
def stats() -> dict[str, StatDefinition]:
    """Define a counting stat, its sample stat and a rate that needs 100 attempts."""
    return {
        YARDS: _stat(YARDS, unit="yards"),
        ATTEMPTS: _stat(ATTEMPTS),
        PCT: _stat(
            PCT,
            unit="fraction",
            decimals=1,
            is_rate=True,
            sample_basis="pass_attempts",
            default_qualifier_minimum=100,
        ),
    }


def _season() -> Season:
    """Return the one season the tests share, creating it on first use."""
    return Season.objects.get_or_create(year=2025)[0]


def _qb(
    stats: dict[str, StatDefinition],
    *,
    yards: float,
    attempts: float,
    pct: float = 0.6,
    position: str = "QB",
    **fields: object,
) -> PlayerSeason:
    """Create a player season with season totals for the three stats."""
    if "team_season" not in fields:
        fields["team_season"] = TeamSeasonFactory.create(season=_season())
    player_season = PlayerSeasonFactory.create(position=position, **fields)
    for key, value in ((YARDS, yards), (ATTEMPTS, attempts), (PCT, pct)):
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=stats[key], value=value
        )
    return player_season


def _game(
    player_season: PlayerSeason,
    stat: StatDefinition,
    *,
    week: int,
    value: float,
    points: tuple[int, int] = (30, 10),
) -> None:
    """Give the player a box-score value in a completed home game."""
    game = GameFactory.create(
        season=player_season.season,
        week=week,
        start_date=KICKOFF + timedelta(days=7 * week),
        completed=True,
        home_team_season=player_season.team_season,
        away_team_season=TeamSeasonFactory.create(season=player_season.season),
        home_points=points[0],
        away_points=points[1],
    )
    PlayerGameStatFactory.create(
        game=game, player_season=player_season, stat_definition=stat, value=value
    )


def test_header_names_position_team_class_and_jersey(
    stats: dict[str, StatDefinition],
) -> None:
    """The header carries position, team link, class year and jersey."""
    team_season = TeamSeasonFactory.create(team=TeamFactory.create(school="Alpha"))
    player_season = _qb(
        stats,
        yards=3000,
        attempts=300,
        team_season=team_season,
        jersey=12,
        class_year=3,
    )
    profile = build_player_profile(player_season.player_id, {})
    assert profile.position == "QB"
    assert profile.team_name == "Alpha"
    assert profile.team_href == team_path(team_season.team)
    assert profile.jersey == "#12"
    assert profile.class_year == "Junior"
    assert profile.cohort_label == "Against FBS QB players"


def test_bar_ranks_against_the_position_group_only(
    stats: dict[str, StatDefinition],
) -> None:
    """A receiver's yards are not in the quarterback cohort."""
    mine = _qb(stats, yards=3000, attempts=300)
    _qb(stats, yards=2000, attempts=300)
    _qb(stats, yards=9000, attempts=5, position="WR")
    bars = {b.key: b for b in build_player_profile(mine.player_id, {}).bars}
    bar = bars[YARDS]
    assert (bar.rank, bar.cohort_size, bar.percentile) == (1, 2, 100.0)
    assert bar.value == "3,000"


def test_unqualified_stat_is_greyed_out_with_the_reason(
    stats: dict[str, StatDefinition],
) -> None:
    """Below the minimum sample the stat has no bar, and the reason is given."""
    mine = _qb(stats, yards=300, attempts=40, pct=0.9)
    bars = {b.key: b for b in build_player_profile(mine.player_id, {}).bars}
    bar = bars[PCT]
    assert bar.percentile is None
    assert bar.value == "90.0%"
    assert bar.note == "Needs 100 pass attempts; has 40."
    assert bars[YARDS].percentile is not None


def test_unqualified_players_are_left_out_of_the_cohort(
    stats: dict[str, StatDefinition],
) -> None:
    """A peer under the minimum does not count in a qualified player's cohort."""
    mine = _qb(stats, yards=3000, attempts=300, pct=0.5)
    _qb(stats, yards=500, attempts=20, pct=0.99)
    _qb(stats, yards=2500, attempts=250, pct=0.7)
    bars = {b.key: b for b in build_player_profile(mine.player_id, {}).bars}
    assert (bars[PCT].rank, bars[PCT].cohort_size) == (2, 2)
    assert bars[ATTEMPTS].cohort_size == 3


def test_game_log_splits_and_trend_use_counting_stats_only(
    stats: dict[str, StatDefinition],
) -> None:
    """Rates are not averaged per game, so the log and trend skip them."""
    mine = _qb(stats, yards=300, attempts=40)
    _game(mine, stats[YARDS], week=1, value=100)
    _game(mine, stats[YARDS], week=2, value=200)
    profile = build_player_profile(mine.player_id, {})
    assert profile.games == 2
    assert profile.game_log is not None
    labels = [c.label for c in profile.game_log.columns]
    assert "passing_yards" in labels
    assert "passing_completion_pct" not in labels
    assert [c.key for c in profile.trend_choices] == [YARDS, ATTEMPTS]
    assert profile.trend is not None
    assert profile.trend.chart["series"][1]["data"] == [100.0, 150.0]  # ty: ignore[not-subscriptable]  # chart is a plain dict
    assert [s.label for s in profile.splits] == ["Venue", "Opponent", "Result"]


def test_games_after_as_of_are_not_shown(stats: dict[str, StatDefinition]) -> None:
    """No lookahead: a game kicking off after ``as_of`` is in no part of the page."""
    mine = _qb(stats, yards=300, attempts=40)
    _game(mine, stats[YARDS], week=1, value=100)
    _game(mine, stats[YARDS], week=3, value=400)
    profile = build_player_profile(
        mine.player_id, {}, as_of=KICKOFF + timedelta(days=7, hours=6)
    )
    assert profile.games == 1
    assert profile.trend is not None
    assert len(profile.trend.table.rows) == 1


def test_older_season_and_unknown_values(stats: dict[str, StatDefinition]) -> None:
    """The latest season shows by default, an older one by ``?season=``."""
    mine = _qb(stats, yards=300, attempts=40)
    older = PlayerSeasonFactory.create(
        player=mine.player,
        team_season=TeamSeasonFactory.create(
            season=Season.objects.get_or_create(year=2020)[0]
        ),
    )
    assert build_player_profile(mine.player_id, {}).season == mine.season_id
    assert build_player_profile(mine.player_id, {"season": "1900"}).season == (
        mine.season_id
    )
    chosen = build_player_profile(mine.player_id, {"season": str(older.season_id)})
    assert chosen.season == older.season_id
    assert [link.year for link in chosen.seasons] == [mine.season_id, older.season_id]


def test_player_without_seasons_still_builds() -> None:
    """A player with no stored season gets a page that says so."""
    profile = build_player_profile(PlayerFactory.create().pk, {})
    assert profile.season is None
    assert profile.bars == ()
    assert profile.game_log is None


def test_unknown_player_is_a_404() -> None:
    """A missing player is a 404."""
    with pytest.raises(Http404):
        build_player_profile(999999, {})


def test_team_roster_links_to_the_profile(stats: dict[str, StatDefinition]) -> None:
    """The player route is registered, so links resolve."""
    mine = _qb(stats, yards=300, attempts=40)
    assert player_url(mine.player_id) == _url(mine.player_id)


def _url(pk: int) -> str:
    """Return the profile URL of player ``pk``."""
    return reverse("stats:player-profile", kwargs={"pk": pk})


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(
    client: Client, stats: dict[str, StatDefinition], who: str
) -> None:
    """Profiles are public data; there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    mine = _qb(stats, yards=300, attempts=40)
    assert client.get(_url(mine.player_id)).status_code == 200


def test_unknown_player_page_is_404(client: Client) -> None:
    """The page answers 404 for a player that does not exist."""
    assert client.get(_url(999999)).status_code == 404


def test_page_has_every_section(
    client: Client, stats: dict[str, StatDefinition]
) -> None:
    """The full page carries header, bars, greyed note, trend chart and log."""
    mine = _qb(stats, yards=300, attempts=40)
    _game(mine, stats[YARDS], week=1, value=100)
    html = squash(client.get(_url(mine.player_id)).content.decode())
    assert mine.player.name in html
    assert "<meter" in html
    assert "Needs 100 pass attempts; has 40." in html
    assert 'data-chart="trend-data"' in html
    assert "Game log" in html
    assert "Splits" in html
    assert 'hx-push-url:inherited="true"' in html


def test_htmx_swap_renders_only_the_trend(
    client: Client, stats: dict[str, StatDefinition]
) -> None:
    """Changing the stat swaps one region and varies the cache on the header."""
    mine = _qb(stats, yards=300, attempts=40)
    response = client.get(_url(mine.player_id), {"stat": YARDS}, headers=PARTIAL)
    html = squash(response.content.decode())
    assert "<html" not in html
    assert 'id="trend"' in html
    assert "Game log" not in html
    assert "HX-Request-Type" in response.headers["Vary"]


def test_game_log_links_each_game_to_its_game_page(
    stats: dict[str, StatDefinition],
) -> None:
    """The opponent cell links the game, also one with no kickoff time."""
    mine = _qb(stats, yards=300, attempts=40)
    _game(mine, stats[YARDS], week=1, value=100)
    game = Game.objects.get()
    Game.objects.filter(pk=game.pk).update(start_date=None, start_time_tbd=True)
    profile = build_player_profile(mine.player_id, {})
    assert profile.game_log is not None
    [row] = profile.game_log.rows
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in str(row[1].value)
