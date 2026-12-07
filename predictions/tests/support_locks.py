"""Shared setup for the lock sweep tests."""

from datetime import timedelta

from predictions.models import PredictiveModel
from predictions.services.classify import hash_snapshot, snapshot_config
from predictions.tests.factories import PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game
from stats.tests.factories import GameFactory

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
KICKOFF = week_start(2)
# The default LOCK_LEAD_MINUTES.
LEAD = timedelta(minutes=60)


def world() -> tuple[Fixture, PredictiveModel]:
    """Play week 1 for three teams and make a model from their ranking."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    # Made after week 1 was played, so those games are history, not tracked.
    created_at = week_start(1) + timedelta(days=1)
    PredictiveModel.objects.filter(pk=model.pk).update(created_at=created_at)
    model.refresh_from_db()
    return fixture, model


def upcoming(
    fixture: Fixture, home: str = "Alpha", away: str = "Bravo", **fields: object
) -> Game:
    """Schedule a week 2 game, kicking off at ``KICKOFF`` unless overridden."""
    values: dict[str, object] = {
        "season_id": SEASON,
        "week": 2,
        "start_date": KICKOFF,
        "home_team_season": fixture.teams[home],
        "away_team_season": fixture.teams[away],
    }
    values.update(fields)
    return GameFactory.create(**values)
