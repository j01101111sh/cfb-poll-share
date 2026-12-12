"""Tests for opponent-adjusted stats: the solver, game reads, SQL ranking."""

from datetime import UTC, datetime, timedelta

import pytest

from rankings.services.stages import OPPONENT_ADJUSTED_KEYS
from stats.models import Season, TeamSeason
from stats.services.derived_sql import is_rankable
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardQuery,
    run_leaderboard,
)
from stats.services.opponent_adjusted import (
    ADJUSTED_KEYS,
    METRICS,
    Observation,
    adjusted_team_stats,
    solve,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025
FIRST = datetime(2025, 9, 6, 19, 0, tzinfo=UTC)


def _team(season: Season, school: str) -> TeamSeason:
    """Create a team season."""
    return TeamSeasonFactory.create(
        season=season, team=TeamFactory.create(school=school)
    )


def test_solver_recovers_a_known_model() -> None:
    """Data built from known offense and defense ratings is solved back."""
    offense = {1: 10.0, 2: 0.0, 3: 0.0, 4: -10.0}
    defense = {1: -5.0, 2: 0.0, 3: 0.0, 4: 5.0}
    observations = [
        Observation(t, o, 20.0 + offense[t] + defense[o])
        for t in offense
        for o in offense
        if t != o
        for _ in range(10)
    ]
    solution = solve(observations, ridge=0.001)
    assert solution is not None
    assert solution.mean == pytest.approx(20.0)
    for team in offense:
        assert solution.offense[team] == pytest.approx(offense[team], abs=0.05)
        assert solution.defense[team] == pytest.approx(defense[team], abs=0.05)


def test_solver_empty_and_shrinkage() -> None:
    """No games gives no solution; a lone game is shrunk toward average."""
    assert solve([]) is None
    # One game: a 40-point team is pulled well below its raw 40-point gap.
    lone = solve([Observation(1, 2, 40.0), Observation(2, 1, 0.0)])
    assert lone is not None
    assert 0 < lone.offense[1] < 20


def test_schedule_strength_is_adjusted_for() -> None:
    """Scoring 30 against strong defenses beats scoring 35 against weak ones."""
    # Teams 1 and 2 play only strong (3) or weak (4) defenses; 3 and 4 also
    # play each other's opponents so the graph is connected.
    observations = [
        Observation(1, 3, 30.0),
        Observation(2, 4, 35.0),
        Observation(5, 3, 10.0),
        Observation(5, 4, 30.0),
        Observation(6, 3, 10.0),
        Observation(6, 4, 30.0),
    ]
    solution = solve(observations, ridge=0.5)
    assert solution is not None
    assert solution.defense[3] < solution.defense[4]
    assert solution.offense[1] > solution.offense[2]


def test_every_adjusted_key_is_seeded_and_rankable() -> None:
    """Each key has a definition, ranks in SQL, and counts as opponent-adjusted."""
    seed_stat_definitions()
    assert len(ADJUSTED_KEYS) == 2 * len(METRICS)
    assert ADJUSTED_KEYS <= OPPONENT_ADJUSTED_KEYS
    assert all(is_rankable(key) for key in ADJUSTED_KEYS)


def test_no_lookahead_game_at_or_after_cutoff_changes_nothing() -> None:
    """A game at or after the cutoff, or with no kickoff time, is never read."""
    season = SeasonFactory.create(year=YEAR)
    a, b, c = _team(season, "A"), _team(season, "B"), _team(season, "C")
    cutoff = FIRST + timedelta(days=14)

    def play(
        home: TeamSeason,
        away: TeamSeason,
        points: tuple[int, int],
        when: datetime | None,
    ) -> None:
        """Create a finished game."""
        GameFactory.create(
            season=season,
            home_team_season=home,
            away_team_season=away,
            home_points=points[0],
            away_points=points[1],
            completed=True,
            start_date=when,
        )

    play(a, b, (30, 10), FIRST)
    play(b, c, (20, 20), FIRST + timedelta(days=7))
    before = adjusted_team_stats(season.pk, before=cutoff)
    play(a, c, (99, 0), cutoff)
    play(c, b, (0, 99), cutoff + timedelta(days=60))
    play(a, b, (0, 99), None)
    assert adjusted_team_stats(season.pk, before=cutoff) == before
    # Without a cutoff the later games are read.
    assert adjusted_team_stats(season.pk) != before


def test_yards_use_both_sides_box_scores() -> None:
    """Yards for a team are its box score; against is the opponent's."""
    season = SeasonFactory.create(year=YEAR)
    a, b = _team(season, "A"), _team(season, "B")
    yards = StatDefinitionFactory.create(key="team.total_yards")
    game = GameFactory.create(
        season=season,
        home_team_season=a,
        away_team_season=b,
        home_points=1,
        away_points=0,
        completed=True,
        start_date=FIRST,
    )
    TeamGameStatFactory.create(
        game=game, team_season=a, stat_definition=yards, value=500
    )
    TeamGameStatFactory.create(
        game=game, team_season=b, stat_definition=yards, value=300
    )
    values = adjusted_team_stats(
        season.pk, ["team.adj_yards_for", "team.adj_yards_against"]
    )
    assert values[a.pk]["team.adj_yards_for"] > values[b.pk]["team.adj_yards_for"]
    assert (
        values[a.pk]["team.adj_yards_against"] < values[b.pk]["team.adj_yards_against"]
    )
    # A game missing one side's box score is skipped, not counted as zero.
    lone = GameFactory.create(
        season=season,
        home_team_season=a,
        away_team_season=b,
        home_points=0,
        away_points=0,
        completed=True,
        start_date=FIRST + timedelta(days=7),
    )
    TeamGameStatFactory.create(game=lone, team_season=a, stat_definition=yards, value=0)
    assert (
        adjusted_team_stats(season.pk, ["team.adj_yards_for"])[a.pk][
            "team.adj_yards_for"
        ]
        == values[a.pk]["team.adj_yards_for"]
    )


def test_leaderboard_sorts_by_an_adjusted_stat() -> None:
    """An adjusted stat ranks in SQL like conference strength does."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    a, b = _team(season, "A"), _team(season, "B")
    GameFactory.create(
        season=season,
        home_team_season=a,
        away_team_season=b,
        home_points=42,
        away_points=7,
        completed=True,
        start_date=FIRST,
    )
    key = "team.adj_points_for"
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=key,
            stat_keys=(key,),
            filters=LeaderboardFilters(),
        )
    )
    assert [r.entity_id for r in page.rows] == [a.pk, b.pk]
    assert page.rows[0].values[key] == page.rows[0].sort_value
