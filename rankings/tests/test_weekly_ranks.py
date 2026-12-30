"""The trajectory's ranks match the results page and read shared rows once."""

from collections.abc import Callable
from typing import cast

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.models import User
from rankings.models import Mode, RankingConfig
from rankings.services.ranking_results import build_results, poll_weeks
from rankings.services.stage_builder import (
    StageRow,
    TermRow,
    build_specs,
    save_stage_ranking,
)
from rankings.services.stages import KIND_COMBINE, KIND_STATS
from rankings.services.weekly_ranks import team_ranks_by_week
from rankings.tests.factories import PointsRuleFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game
from stats.tests.factories import PollFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Start with no cached scores, which tests with the same recipe would share."""
    cache.clear()


def _season(weeks: int) -> Fixture:
    """Play ``weeks`` weeks whose leader changes, each with a poll release."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    season = fixture.teams["Alpha"].season
    for week in range(1, weeks + 1):
        lead = 300.0 + 200.0 * (week % 2)
        add_game(
            fixture,
            week,
            week_start(week),
            {"Alpha": (lead, 1.0), "Bravo": (400.0, 1.0), "Charlie": (350.0, 2.0)},
        )
        PollFactory.create(season=season, week=week)
    return fixture


def _weighted(config: RankingConfig) -> None:
    """Leave the fixture's weighted ranking as it is."""


def _recency(config: RankingConfig) -> None:
    """Weigh recent games more, which scores even the latest week from box scores."""
    config.recency_half_life_weeks = 2
    config.save()


def _formula(config: RankingConfig) -> None:
    """Turn the ranking into a formula ranking."""
    config.components.all().delete()
    config.formula = "total_yards - turnovers_lost"
    config.save()


def _points(config: RankingConfig) -> None:
    """Turn the ranking into a game-points ranking that rewards wins."""
    config.components.all().delete()
    config.mode = Mode.POINTS
    config.save()
    PointsRuleFactory.create(config=config)
    Game.objects.filter(season_id=SEASON).update(
        completed=True, home_points=21, away_points=7
    )


def _staged(config: RankingConfig) -> None:
    """Turn the ranking into a two-step ranking."""
    config.components.all().delete()
    config.mode = Mode.STAGED
    config.save()
    assert config.owner is not None
    rows = [
        StageRow(KIND_STATS, "Offense", terms=[TermRow(GAME_LEVEL_KEYS[0], "1")]),
        StageRow(KIND_COMBINE, "Overall", terms=[TermRow("0", "1")]),
    ]
    _specs, problems = build_specs(rows)  # also parses the typed weights
    assert not problems
    save_stage_ranking(config, cast(User, config.owner), rows)


def _expected(config: RankingConfig, team_season_id: int) -> list[int | None]:
    """Return the team's rank on the results page of each poll week, uncached."""
    ranks: list[int | None] = []
    for week in poll_weeks(SEASON):
        cache.clear()
        rows = build_results(config, week.key).rows
        ranks.append(
            next((r.rank for r in rows if r.team_season_id == team_season_id), None)
        )
    return ranks


@pytest.mark.parametrize("kind", [_weighted, _recency, _formula, _points, _staged])
def test_ranks_match_the_results_page_of_every_week(
    kind: Callable[[RankingConfig], None],
) -> None:
    """Each week's rank is the one the ranking's own page shows for that week."""
    fixture = _season(4)
    kind(fixture.config)
    team_season_id = fixture.teams["Alpha"].pk
    cache.clear()

    ranks = team_ranks_by_week(fixture.config, poll_weeks(SEASON), team_season_id)

    assert ranks == _expected(fixture.config, team_season_id)
    assert any(rank is not None for rank in ranks)


@pytest.mark.parametrize("weeks", [2, 6])
def test_cached_weeks_add_no_queries(weeks: int) -> None:
    """With the scores cached, more weeks do not mean more queries."""
    fixture = _season(weeks)
    all_weeks = poll_weeks(SEASON)
    team_season_id = fixture.teams["Alpha"].pk
    team_ranks_by_week(fixture.config, all_weeks, team_season_id)

    with CaptureQueriesContext(connection) as queries:
        team_ranks_by_week(fixture.config, all_weeks, team_season_id)

    # Team, components, week cutoffs, data version, then the latest week's own
    # data version check.
    assert len(queries) == 5


def test_a_team_from_another_season_has_no_ranks() -> None:
    """A team season the ranking's season lacks is blank at every week."""
    fixture = _season(2)

    assert team_ranks_by_week(fixture.config, poll_weeks(SEASON), 0) == [None, None]
