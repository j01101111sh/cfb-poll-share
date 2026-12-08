"""Tests for conference strength: the measure, edge cases, SQL ranking, as-of."""

from datetime import UTC, datetime, timedelta

import pytest

from stats.models import Classification, Conference, Season, TeamSeason
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    conference_strengths,
    team_conference_strength,
)
from stats.services.derived_team_stats import team_season_values
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardQuery,
    run_leaderboard,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025
KICKOFF = datetime(2025, 9, 6, 19, 0, tzinfo=UTC)


def _team(
    season: Season,
    conference: Conference | None,
    school: str,
    classification: str = Classification.FBS,
) -> TeamSeason:
    """Create a team season in a conference."""
    return TeamSeasonFactory.create(
        season=season,
        conference=conference,
        classification=classification,
        team=TeamFactory.create(school=school),
    )


def _play(
    season: Season,
    home: TeamSeason,
    away: TeamSeason,
    home_points: int,
    away_points: int,
    *,
    when: datetime | None = KICKOFF,
) -> None:
    """Create a finished game."""
    GameFactory.create(
        season=season,
        home_team_season=home,
        away_team_season=away,
        home_points=home_points,
        away_points=away_points,
        completed=True,
        start_date=when,
    )


def _by_name(season: Season) -> dict[str, float | None]:
    """Return each conference's strength by name."""
    return {c.name: c.strength for c in conference_strengths(season.pk)}


def test_strength_is_non_conference_win_pct_against_fbs() -> None:
    """Hand-worked: Big wins 3 of 4 against the Little conference, ties none."""
    season = SeasonFactory.create(year=YEAR)
    big = ConferenceFactory.create(name="Big")
    little = ConferenceFactory.create(name="Little")
    b = [_team(season, big, f"B{i}") for i in range(2)]
    c = [_team(season, little, f"L{i}") for i in range(2)]
    _play(season, b[0], c[0], 30, 10)
    _play(season, c[1], b[1], 14, 21)
    _play(season, b[0], c[1], 35, 0)
    _play(season, c[0], b[1], 28, 24)
    strengths = _by_name(season)
    assert strengths == {"Big": 0.75, "Little": 0.25}
    row = next(r for r in conference_strengths(season.pk) if r.name == "Big")
    assert (row.vs_fbs.wins, row.vs_fbs.losses) == (3, 1)
    assert row.margin == (20 + 7 + 35 - 4) / 4
    assert row.teams == 2


def test_ties_count_half() -> None:
    """A non-conference tie is half a win for both conferences."""
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    _play(season, _team(season, a, "A1"), _team(season, b, "B1"), 20, 20)
    assert _by_name(season) == {"A": 0.5, "B": 0.5}


def test_conference_games_do_not_count() -> None:
    """Games inside one conference say nothing about its strength."""
    season = SeasonFactory.create(year=YEAR)
    a = ConferenceFactory.create(name="A")
    _play(season, _team(season, a, "A1"), _team(season, a, "A2"), 50, 0)
    assert _by_name(season) == {"A": None}


def test_fcs_opponents_are_listed_apart() -> None:
    """A win over an FCS team is in ``vs_lower`` and not in the strength."""
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    fcs = ConferenceFactory.create(name="FCS Conf", classification="fcs")
    a1, b1 = _team(season, a, "A1"), _team(season, b, "B1")
    cupcake = _team(season, fcs, "Cupcake", Classification.FCS)
    other = _team(season, None, "Lower", Classification.OTHER)
    _play(season, a1, cupcake, 60, 0)
    _play(season, a1, other, 60, 0)
    _play(season, a1, b1, 10, 20)
    rows = {r.name: r for r in conference_strengths(season.pk)}
    assert rows["A"].strength == 0.0  # only the loss to B counts
    assert (rows["A"].vs_lower.wins, rows["A"].vs_lower.games) == (2, 2)
    assert "FCS Conf" not in rows  # FCS conferences are not listed


def test_independents_always_play_non_conference() -> None:
    """Two independents meeting is non-conference, though they share a label."""
    season = SeasonFactory.create(year=YEAR)
    ind = ConferenceFactory.create(name="FBS Independents")
    _play(season, _team(season, ind, "I1"), _team(season, ind, "I2"), 21, 7)
    row = conference_strengths(season.pk)[0]
    assert row.strength == 0.5  # one win and one loss, both inside the group


def test_team_without_a_conference_is_skipped_but_counts_for_opponent() -> None:
    """A team with no conference has no strength; its opponent still earns credit."""
    season = SeasonFactory.create(year=YEAR)
    a = ConferenceFactory.create(name="A")
    a1, nobody = _team(season, a, "A1"), _team(season, None, "Nobody")
    _play(season, a1, nobody, 7, 3)
    assert _by_name(season) == {"A": 1.0}
    assert nobody.pk not in team_conference_strength(season.pk)


def test_membership_is_per_season() -> None:
    """A team that moved is counted in the conference of each season."""
    old, new = SeasonFactory.create(year=2024), SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    team = TeamFactory.create(school="Mover")
    rival = TeamFactory.create(school="Rival")
    for season, conf in ((old, a), (new, b)):
        mover = TeamSeasonFactory.create(season=season, team=team, conference=conf)
        other = TeamSeasonFactory.create(
            season=season,
            team=rival,
            conference=ConferenceFactory.create(name=f"R{season.year}"),
        )
        _play(season, mover, other, 10, 3)
    assert _by_name(old) == {"A": 1.0, "R2024": 0.0}
    assert _by_name(new) == {"B": 1.0, "R2025": 0.0}


def test_top_and_bottom_team() -> None:
    """The best and worst overall records name the conference's extremes."""
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    a1, a2 = _team(season, a, "Winner"), _team(season, a, "Loser")
    b1 = _team(season, b, "Other")
    _play(season, a1, b1, 10, 0)
    _play(season, a2, b1, 0, 10)
    row = next(r for r in conference_strengths(season.pk) if r.name == "A")
    assert row.top is not None
    assert row.bottom is not None
    assert (row.top.school, row.bottom.school) == ("Winner", "Loser")


def test_unplayed_cancelled_and_unscored_games_are_ignored() -> None:
    """Only finished, scored, non-cancelled games that have kicked off count."""
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    a1, b1 = _team(season, a, "A1"), _team(season, b, "B1")
    GameFactory.create(season=season, home_team_season=a1, away_team_season=b1)
    GameFactory.create(
        season=season,
        home_team_season=a1,
        away_team_season=b1,
        home_points=9,
        away_points=0,
        completed=True,
        cancelled=True,
        start_date=KICKOFF,
    )
    assert _by_name(season) == {"A": None, "B": None}


def test_no_lookahead_before_cutoff() -> None:
    """Games at or after the cutoff, or with no kickoff time, change nothing."""
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    a1, b1 = _team(season, a, "A1"), _team(season, b, "B1")
    _play(season, a1, b1, 10, 3)
    cutoff = KICKOFF + timedelta(days=7)
    before = team_conference_strength(season.pk, before=cutoff)
    _play(season, b1, a1, 99, 0, when=cutoff)
    _play(season, b1, a1, 99, 0, when=cutoff + timedelta(days=30))
    _play(season, b1, a1, 99, 0, when=None)
    assert team_conference_strength(season.pk, before=cutoff) == before
    assert before == {a1.pk: 1.0, b1.pk: 0.0}
    # Without a cutoff the later games are read.
    assert team_conference_strength(season.pk)[a1.pk] < 1.0


def test_team_stat_in_python_and_sql() -> None:
    """The team stat is its conference's strength, and ranks in SQL."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b = ConferenceFactory.create(name="A"), ConferenceFactory.create(name="B")
    a1, b1 = _team(season, a, "A1"), _team(season, b, "B1")
    _play(season, a1, b1, 10, 3)
    assert team_season_values(a1.pk)[CONFERENCE_STRENGTH_KEY] == 1.0
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=CONFERENCE_STRENGTH_KEY,
            stat_keys=(CONFERENCE_STRENGTH_KEY,),
            filters=LeaderboardFilters(),
        )
    )
    assert [(r.entity_id, r.sort_value) for r in page.rows] == [
        (a1.pk, 1.0),
        (b1.pk, 0.0),
    ]
    assert page.rows[0].values[CONFERENCE_STRENGTH_KEY] == 1.0
