"""Tests for the team profile service and page (E11-02)."""

from datetime import UTC, datetime, timedelta

import pytest
from django.http import Http404
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import (
    Classification,
    Game,
    PollType,
    SeasonType,
    StatDefinition,
    Team,
    TeamSeason,
)
from stats.services import team_profile_page
from stats.services.profile_links import matchup_url, player_url
from stats.services.profile_percentile import Cohort, team_cohort_median
from stats.services.team_codes import team_path
from stats.services.team_profile_page import build_team_profile
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    PlayerSeasonFactory,
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

KICKOFF = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)
YARDS = "team.total_yards"
PARTIAL = {"HX-Request-Type": "partial"}


@pytest.fixture(autouse=True)
def stored_stat_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point every stat list at one stored stat, so no derived-stat seed is needed."""
    for name in ("PERCENTILE_STAT_KEYS", "TREND_STAT_KEYS", "SPLIT_STAT_KEYS"):
        monkeypatch.setattr(team_profile_page, name, (YARDS,))


def _yards() -> StatDefinition:
    """Create the total yards stat."""
    return StatDefinitionFactory.create(
        key=YARDS, source_field="totalYards", short_label="Yards", decimals=0
    )


def _game(
    team: TeamSeason,
    stat: StatDefinition,
    *,
    week: int,
    points: tuple[int, int],
    yards: float,
    home: bool = True,
    **fields: object,
) -> Game:
    """Create a completed game for ``team`` with its score as (team, opponent)."""
    other = TeamSeasonFactory.create(season=team.season)
    own, against = points
    sides = (
        {"home_team_season": team, "away_team_season": other}
        if home
        else {"home_team_season": other, "away_team_season": team}
    )
    game = GameFactory.create(
        season=team.season,
        week=week,
        start_date=KICKOFF + timedelta(days=7 * week),
        completed=True,
        home_points=own if home else against,
        away_points=against if home else own,
        **sides,
        **fields,
    )
    TeamGameStatFactory.create(
        game=game, team_season=team, stat_definition=stat, value=yards
    )
    return game


def _team_with_season() -> TeamSeason:
    """Create a team in a named conference with a season-total yards value."""
    stat = _yards()
    team = TeamSeasonFactory.create(
        team=TeamFactory.create(school="Alpha"),
        conference=ConferenceFactory.create(name="Big Test"),
    )
    TeamSeasonStatFactory.create(team_season=team, stat_definition=stat, value=900)
    return team


def test_profile_header_record_and_polls() -> None:
    """The header shows the conference, both records and the latest poll ranks."""
    team = _team_with_season()
    stat = StatDefinition.objects.get(key=YARDS)
    _game(team, stat, week=1, points=(30, 10), yards=400, conference_game=True)
    _game(team, stat, week=2, points=(10, 20), yards=200, home=False)
    for week, rank in ((1, 9), (2, 7)):
        PollEntryFactory.create(
            team_season=team,
            rank=rank,
            poll=PollFactory.create(
                season=team.season,
                week=week,
                poll_type=PollType.AP,
                season_type=SeasonType.REGULAR,
            ),
        )
    profile = build_team_profile(team.team_id, {})
    assert profile.season == team.season_id
    assert profile.conference == "Big Test"
    assert profile.record == "1-1"
    assert profile.conference_record == "1-0"
    assert [(p.label, p.rank, p.week) for p in profile.polls] == [("AP Top 25", 7, 2)]


def test_percentile_bar_points_the_same_way() -> None:
    """The bar is the polarity-adjusted percentile and says where the team ranks."""
    team = _team_with_season()
    other = TeamSeasonFactory.create(season=team.season)
    TeamSeasonStatFactory.create(
        team_season=other,
        stat_definition=StatDefinition.objects.get(key=YARDS),
        value=500,
    )
    (bar,) = build_team_profile(team.team_id, {}).bars
    assert (bar.rank, bar.cohort_size, bar.percentile) == (1, 2, 100.0)
    assert bar.value == "900"


def test_game_log_splits_and_trend() -> None:
    """The log, splits and trend all read the same counted games."""
    team = _team_with_season()
    stat = StatDefinition.objects.get(key=YARDS)
    _game(team, stat, week=1, points=(30, 10), yards=400)
    _game(team, stat, week=2, points=(10, 20), yards=200, home=False)
    profile = build_team_profile(team.team_id, {})
    assert profile.game_log is not None
    values = [[c.value for c in row] for row in profile.game_log.rows]
    assert values[0][3] == "W 30-10"
    assert ">at " in str(values[1][1])
    assert values[1][4] == "200"
    assert {s.label for s in profile.splits} == {"Venue", "Opponent", "Result"}
    assert profile.trend is not None
    assert profile.trend.chart["series"][1]["data"] == [400.0, 300.0]  # ty: ignore[not-subscriptable]  # chart is a plain dict


def test_games_after_as_of_are_not_shown() -> None:
    """No lookahead: a game kicking off after ``as_of`` is in no part of the page."""
    team = _team_with_season()
    stat = StatDefinition.objects.get(key=YARDS)
    _game(team, stat, week=1, points=(30, 10), yards=400)
    _game(team, stat, week=3, points=(0, 50), yards=100)
    profile = build_team_profile(
        team.team_id, {}, as_of=KICKOFF + timedelta(days=7, hours=6)
    )
    assert profile.games == 1
    assert profile.record == "1-0"
    assert profile.trend is not None
    assert len(profile.trend.table.rows) == 1


def test_unknown_season_and_stat_fall_back() -> None:
    """Bad query values show the latest season and the first trend stat."""
    team = _team_with_season()
    profile = build_team_profile(team.team_id, {"season": "1900", "stat": "nope"})
    assert profile.season == team.season_id
    assert [c.key for c in profile.trend_choices if c.selected] == [YARDS]


def test_older_season_can_be_chosen() -> None:
    """``season`` picks another year and the season links name every year."""
    team = _team_with_season()
    older = TeamSeasonFactory.create(
        team=team.team, season=SeasonFactory.create(year=1999)
    )
    profile = build_team_profile(team.team_id, {"season": "1999"})
    assert profile.season == older.season_id
    assert [(s.year, s.current) for s in profile.seasons] == [
        (team.season_id, False),
        (1999, True),
    ]


def test_team_without_seasons_still_builds() -> None:
    """A team with no stored season gets an empty page, not an error."""
    team = TeamFactory.create()
    profile = build_team_profile(team.pk, {})
    assert profile.season is None
    assert profile.game_log is None


def test_unknown_team_is_a_404() -> None:
    """A missing team raises Http404."""
    with pytest.raises(Http404):
        build_team_profile(999999, {})


def test_roster_links_to_player_profiles() -> None:
    """Players are listed and link to their profile; the compare link is set too."""
    team = _team_with_season()
    player_season = PlayerSeasonFactory.create(
        team_season=team, season=team.season, position="QB"
    )
    profile = build_team_profile(team.team_id, {})
    assert len(profile.roster) == 1
    assert profile.roster[0].href == player_url(player_season.player_id)
    assert profile.roster[0].href is not None
    assert matchup_url(1) == f"{reverse('stats:matchup')}?team=1"


def _url(pk: int) -> str:
    """Return the canonical profile URL of team ``pk``."""
    team = Team.objects.filter(pk=pk).first()
    if team is None:
        return reverse("stats:team-profile", kwargs={"pk": pk})
    return team_path(team)


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(client: Client, who: str) -> None:
    """Profiles are public data; there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    team = _team_with_season()
    assert client.get(_url(team.team_id)).status_code == 200


def test_unknown_team_page_is_404(client: Client) -> None:
    """The page answers 404 for a team that does not exist."""
    assert client.get(_url(999999)).status_code == 404


def test_page_has_every_section(client: Client) -> None:
    """The full page carries the header, bars, trend chart, log and roster."""
    team = _team_with_season()
    stat = StatDefinition.objects.get(key=YARDS)
    _game(team, stat, week=1, points=(30, 10), yards=400)
    PlayerSeasonFactory.create(team_season=team, season=team.season)
    html = squash(client.get(_url(team.team_id)).content.decode())
    assert "Alpha" in html
    assert "Big Test" in html
    assert "<meter" in html
    assert 'data-chart="trend-data"' in html
    assert 'id="trend-data"' in html
    assert "Game log" in html
    assert 'id="roster"' in html
    assert 'hx-push-url:inherited="true"' in html


def test_htmx_swap_renders_only_the_trend(client: Client) -> None:
    """Changing the stat swaps one region and varies the cache on the header."""
    team = _team_with_season()
    response = client.get(_url(team.team_id), {"stat": YARDS}, headers=PARTIAL)
    html = squash(response.content.decode())
    assert "<html" not in html
    assert 'id="trend"' in html
    assert "Game log" not in html
    assert "HX-Request-Type" in response.headers["Vary"]


def _stat_for(team: TeamSeason, value: float) -> None:
    """Store a total yards value for ``team``."""
    TeamSeasonStatFactory.create(
        team_season=team,
        stat_definition=StatDefinition.objects.get(key=YARDS),
        value=value,
    )


def test_medians_for_fbs_and_conference() -> None:
    """The bar carries the FBS median and the median of the team's conference."""
    team = _team_with_season()  # 900 yards, in "Big Test"
    mate = TeamSeasonFactory.create(season=team.season, conference=team.conference)
    _stat_for(mate, 500)
    outsider = TeamSeasonFactory.create(season=team.season)
    _stat_for(outsider, 100)
    (bar,) = build_team_profile(team.team_id, {}).bars
    assert bar.fbs_median == "500"
    assert bar.conference_median == "700"


def test_median_of_an_odd_cohort_and_a_cohort_of_one() -> None:
    """An odd cohort gives its middle value; a lone team is its own median."""
    team = _team_with_season()
    definition = StatDefinition.objects.get(key=YARDS)
    assert team_cohort_median(definition, team, Cohort.FBS) == 900
    for value in (100, 300):
        _stat_for(TeamSeasonFactory.create(season=team.season), value)
    assert team_cohort_median(definition, team, Cohort.FBS) == 300


def test_median_uses_that_seasons_membership_and_skips_other_seasons() -> None:
    """Conference medians use the season's members, not other years' teams."""
    team = _team_with_season()
    definition = StatDefinition.objects.get(key=YARDS)
    old = TeamSeasonFactory.create(
        season=SeasonFactory.create(year=team.season_id - 1),
        conference=team.conference,
    )
    _stat_for(old, 10)
    assert team_cohort_median(definition, team, Cohort.CONFERENCE) == 900


def test_no_median_when_the_cohort_does_not_apply() -> None:
    """An FCS team has no FBS median and an independent no conference median."""
    stat = _yards()
    fcs = TeamSeasonFactory.create(classification=Classification.FCS, conference=None)
    _stat_for(fcs, 300)
    assert team_cohort_median(stat, fcs, Cohort.FBS) is None
    assert team_cohort_median(stat, fcs, Cohort.CONFERENCE) is None
    bar = build_team_profile(fcs.team_id, {}).bars
    assert all(b.fbs_median == "\u2014" for b in bar)


def test_median_of_a_derived_stat_uses_its_sql_expression() -> None:
    """A derived ratio stat has a median over the SQL expression."""
    ypp = StatDefinitionFactory.create(
        key="team.yards_per_play",
        is_derived=True,
        source_endpoint="",
        source_field="",
        decimals=2,
    )
    yards = _yards()
    plays = StatDefinitionFactory.create(
        key="team.off_plays", source_field="totalPlays", decimals=0
    )
    team = TeamSeasonFactory.create()
    for total, count in ((600, 100), (700, 100), (1000, 100)):
        member = TeamSeasonFactory.create(season=team.season)
        _stat_for(member, total)
        TeamSeasonStatFactory.create(
            team_season=member, stat_definition=plays, value=count
        )
    del yards
    assert team_cohort_median(ypp, team, Cohort.FBS) == 7.0


def test_median_rejects_a_player_stat() -> None:
    """A stat of the other entity is a profile query error."""
    from stats.services.profile_games import InvalidProfileQueryError

    definition = StatDefinitionFactory.create(key="player.x", entity="player")
    with pytest.raises(InvalidProfileQueryError):
        team_cohort_median(definition, TeamSeasonFactory.create(), Cohort.FBS)


def test_page_shows_the_medians(client: Client) -> None:
    """The rendered page labels both medians."""
    team = _team_with_season()
    html = squash(client.get(team_path(team.team)).content.decode())
    assert "FBS median 900" in html
    assert "Big Test median 900" in html


def test_game_log_links_each_game_to_its_game_page() -> None:
    """The opponent cell links the game, also one with no kickoff time."""
    team = _team_with_season()
    stat = StatDefinition.objects.get(key=YARDS)
    games = [_game(team, stat, week=w, points=(30, 10), yards=400) for w in (1, 2)]
    Game.objects.filter(pk=games[1].pk).update(start_date=None, start_time_tbd=True)
    profile = build_team_profile(team.team_id, {})
    assert profile.game_log is not None
    cells = " ".join(str(row[1].value) for row in profile.game_log.rows)
    for game in games:
        assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in cells
