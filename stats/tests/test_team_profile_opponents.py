"""The team page's opponent filter: Power 4 and conference opponents (#552)."""

from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from stats.models import Conference, Game, TeamSeason
from stats.services import team_profile_page
from stats.services.opponent_filter import (
    OpponentScope,
    is_power_4,
    parse_scope,
)
from stats.services.team_codes import team_path
from stats.services.team_profile_page import build_team_profile
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

KICKOFF = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)
YARDS = "team.total_yards"
SEC, BIG_TEN, MAC, IND = 8, 5, 15, 18


@pytest.fixture(autouse=True)
def stored_stat_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point every stat list at one stored stat, so no derived-stat seed is needed."""
    StatDefinitionFactory.create(
        key=YARDS, source_field="totalYards", short_label="Yards", decimals=0
    )
    for name in ("PERCENTILE_STAT_KEYS", "TREND_STAT_KEYS", "SPLIT_STAT_KEYS"):
        monkeypatch.setattr(team_profile_page, name, (YARDS,))


def _conference(cfbd_id: int, name: str) -> Conference:
    """Return the conference with this CFBD id, creating it once."""
    found = Conference.objects.filter(cfbd_id=cfbd_id).first()
    return found or ConferenceFactory.create(cfbd_id=cfbd_id, name=name)


def _opponent(
    cfbd_id: int | None, name: str, *, season: int = 2025, team_cfbd: int | None = None
) -> TeamSeason:
    """Create an opponent's season in a conference (none when ``cfbd_id`` is None)."""
    conference = _conference(cfbd_id, name) if cfbd_id is not None else None
    team = TeamFactory.create(
        **({"cfbd_id": team_cfbd} if team_cfbd is not None else {})
    )
    return TeamSeasonFactory.create(
        team=team, season=SeasonFactory.create(year=season), conference=conference
    )


def _play(team: TeamSeason, other: TeamSeason, week: int) -> Game:
    """Create a home win for ``team`` over ``other``."""
    return GameFactory.create(
        season=team.season,
        week=week,
        start_date=KICKOFF + timedelta(days=7 * week),
        completed=True,
        home_team_season=team,
        away_team_season=other,
        home_points=30,
        away_points=10,
    )


def _team(conference: Conference | None) -> TeamSeason:
    """Create the team whose page is built, in 2025."""
    return TeamSeasonFactory.create(
        team=TeamFactory.create(school="Alpha"),
        season=SeasonFactory.create(year=2025),
        conference=conference,
    )


def _profile(team: TeamSeason, scope: str) -> team_profile_page.TeamProfile:
    """Build the page for the team with the opponent filter ``scope``."""
    return build_team_profile(team.team_id, {"opponents": scope})


def test_power_4_keeps_only_power_4_opponents_that_season() -> None:
    """Power 4 membership comes from the opponent's conference that season."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(BIG_TEN, "Big Ten"), 1)
    _play(team, _opponent(MAC, "MAC"), 2)
    assert _profile(team, "p4").games == 1
    assert _profile(team, "all").games == 2


def test_power_4_depends_on_the_season_of_the_game() -> None:
    """A team that changed conference counts by the season of the game."""
    assert is_power_4(9, 1, 2023)
    assert not is_power_4(9, 1, 2024)
    assert not is_power_4(MAC, 1, 2025)
    assert not is_power_4(None, 1, 2025)


def test_notre_dame_counts_as_a_power_4_opponent() -> None:
    """Notre Dame is independent but is a named Power 4 exception."""
    team = _team(_conference(MAC, "MAC"))
    _play(team, _opponent(IND, "FBS Independents", team_cfbd=87), 1)
    _play(team, _opponent(IND, "FBS Independents"), 2)
    assert _profile(team, "p4").games == 1


def test_notre_dame_as_the_team_still_gets_p4_filter() -> None:
    """An independent team's own games against Power 4 teams are kept."""
    team = _team(_conference(IND, "FBS Independents"))
    _play(team, _opponent(SEC, "SEC"), 1)
    _play(team, _opponent(MAC, "MAC"), 2)
    assert _profile(team, "p4").games == 1


def test_conference_keeps_same_conference_opponents() -> None:
    """Conference opponents share the team's conference that season."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(SEC, "SEC"), 1)
    _play(team, _opponent(BIG_TEN, "Big Ten"), 2)
    profile = _profile(team, "conference")
    assert profile.games == 1
    assert profile.record == "1-0"


def test_independent_team_has_no_conference_opponents() -> None:
    """Independents are not a league, so the filter is empty, not all games."""
    team = _team(_conference(IND, "FBS Independents"))
    _play(team, _opponent(IND, "FBS Independents"), 1)
    profile = _profile(team, "conference")
    assert profile.games == 0
    assert profile.game_log is not None
    assert not profile.game_log.rows


def test_splits_trend_and_log_follow_the_filter() -> None:
    """The game log, trend and splits all drop the filtered-out games."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(SEC, "SEC"), 1)
    _play(team, _opponent(MAC, "MAC"), 2)
    profile = _profile(team, "p4")
    assert profile.game_log is not None
    assert len(profile.game_log.rows) == 1
    assert profile.trend is not None
    assert len(profile.trend.table.rows) == 1
    assert profile.scope_summary == "Showing games against Power 4 opponents, 1 game"


def test_unknown_scope_means_all_opponents() -> None:
    """A bad query value falls back to every opponent."""
    assert parse_scope("nope") is OpponentScope.ALL
    assert parse_scope(None) is OpponentScope.ALL


def test_filter_accepts_everything_for_all() -> None:
    """The all-opponents filter never rejects a game."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(MAC, "MAC"), 1)
    assert _profile(team, "all").games == 1


def test_page_shows_the_filter_and_an_empty_state(client: Client) -> None:
    """The page renders the control, the summary and a way back when empty."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(MAC, "MAC"), 1)
    url = team_path(team.team)
    page = client.get(url, {"opponents": "p4"}).content.decode()
    assert 'name="opponents"' in page
    assert "Showing games against Power 4 opponents, 0 games" in page
    assert "Show all opponents" in page


def test_filter_adds_no_per_game_queries() -> None:
    """The opponent filter costs the same queries however many games there are."""
    team = _team(_conference(SEC, "SEC"))
    _play(team, _opponent(SEC, "SEC"), 1)
    # The first page build also loads the runtime settings into the cache (the
    # player stats toggle); warm it so only per-game queries could differ.
    _profile(team, "p4")
    with CaptureQueriesContext(connection) as few:
        _profile(team, "p4")
    for week in range(2, 8):
        _play(team, _opponent(BIG_TEN, "Big Ten"), week)
    with CaptureQueriesContext(connection) as many:
        _profile(team, "p4")
    assert len(many) == len(few)
