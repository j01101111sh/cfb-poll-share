"""The inputs a lock sweep shares are read once, and never from a later moment."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.tests.support.clock import frozen_clock
from predictions.models import Pick, PredictiveModel
from predictions.services.lock_inputs import LockInputs
from predictions.services.lock_sweep import run_lock_sweep
from predictions.tests.factories import PredictiveModelFactory
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world
from rankings.tests.support_results import week_start
from stats.models import PollType, RatingSystem
from stats.tests.factories import (
    BettingLineFactory,
    PollEntryFactory,
    PollFactory,
    TeamRatingFactory,
)

pytestmark = pytest.mark.django_db

# Tables holding inputs that games and models share.
SHARED = (
    "stats_poll",
    "stats_pollentry",
    "stats_teamrating",
    "stats_bettingline",
    "stats_teamgamestat",
)
MATCHUPS = (("Alpha", "Bravo"), ("Charlie", "Alpha"), ("Bravo", "Charlie"))


def _shared_reads(games: int, models: int) -> dict[str, int]:
    """Sweep ``games`` games for ``models`` like models; count reads per table."""
    fixture, model = world()
    season = fixture.teams["Alpha"].season
    for _ in range(models - 1):
        PredictiveModelFactory.create(
            config_snapshot=model.config_snapshot, config_hash=model.config_hash
        )
    PredictiveModel.objects.update(created_at=model.created_at)
    seen = KICKOFF - timedelta(days=3)
    for poll_type in (PollType.AP, PollType.COACHES):
        poll = PollFactory.create(
            season=season, week=2, poll_type=poll_type, first_seen_at=seen
        )
        PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"])
    for team in fixture.teams.values():
        TeamRatingFactory.create(season=season, team_season=team, available_from=seen)
    for home, away in MATCHUPS[:games]:
        BettingLineFactory.create(game=upcoming(fixture, home, away), fetched_at=seen)
    with (
        frozen_clock(KICKOFF - LEAD),
        CaptureQueriesContext(connection) as queries,
    ):
        summary = run_lock_sweep()
    assert summary.picks == games * models
    return {
        table: sum(
            query["sql"].startswith("SELECT") and f'FROM "{table}"' in query["sql"]
            for query in queries.captured_queries
        )
        for table in SHARED
    }


@pytest.mark.parametrize(("games", "models"), [(1, 1), (3, 2)])
def test_shared_inputs_are_read_once_per_sweep(games: int, models: int) -> None:
    """More games and more models of one recipe add no reads of shared inputs."""
    assert _shared_reads(games, models) == {
        # AP, CFP and Coaches.
        "stats_poll": 3,
        "stats_pollentry": 2,
        # One per system, plus the rows of the one system that has a release.
        "stats_teamrating": 5,
        "stats_bettingline": 1,
        "stats_teamgamestat": 4,
    }


def test_an_earlier_moment_never_sees_what_a_later_one_read() -> None:
    """Asked about a later moment first, the cache still answers for the earlier one."""
    fixture, model = world()
    season = fixture.teams["Alpha"].season
    game = upcoming(fixture)
    early = KICKOFF - timedelta(days=2)
    late = KICKOFF - timedelta(hours=1)
    stored = KICKOFF - timedelta(days=1)
    poll = PollFactory.create(
        season=season, week=2, poll_type=PollType.AP, first_seen_at=stored
    )
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"])
    TeamRatingFactory.create(
        season=season,
        team_season=fixture.teams["Alpha"],
        available_from=stored,
    )
    BettingLineFactory.create(game=game, spread=Decimal(-7), fetched_at=stored)
    inputs = LockInputs()

    assert inputs.poll_in_force(game, PollType.AP, late) == poll
    assert inputs.release_before(game.season_id, RatingSystem.SP, late) is not None
    assert inputs.consensus_line(game, late) is not None

    assert inputs.poll_in_force(game, PollType.AP, early) is None
    assert inputs.release_before(game.season_id, RatingSystem.SP, early) is None
    assert inputs.consensus_line(game, early) is None
    after_week_1 = inputs.team_scores(model, game.season_id, late)
    before_week_1 = inputs.team_scores(model, game.season_id, week_start(1))
    assert after_week_1.scores
    assert not before_week_1.scores
    assert not Pick.objects.exists()
