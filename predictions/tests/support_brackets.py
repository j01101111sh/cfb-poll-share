"""Shared setup for the playoff bracket tests: a 12-team field with game stats."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from accounts.models import User
from accounts.tests.factories import UserFactory
from predictions.models import PlayoffField, PlayoffSeed, PredictiveModel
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
from stats.models import Game, SeasonType, TeamSeason
from stats.tests.factories import GameFactory, TeamFactory, TeamSeasonFactory

# The first playoff kickoff, and a moment well before it.
LOCK_AT = datetime(2031, 12, 20, 17, 0, tzinfo=UTC)
NOW = LOCK_AT - timedelta(days=3)


@dataclass(frozen=True, slots=True)
class BracketWorld:
    """Twelve teams that played one scored game each, a model and a field."""

    fixture: Fixture
    owner: User
    model: PredictiveModel
    field: PlayoffField
    teams: dict[int, TeamSeason]


def default_strengths() -> dict[int, float]:
    """Return strengths that make seed 1 best and seed 12 worst."""
    return {seed: 700.0 - 25.0 * seed for seed in range(1, 13)}


def build_world(
    strengths: Mapping[int, float] | None = None, *, complete: bool = True
) -> BracketWorld:
    """Make the teams, their week 1 box scores, a model and the 12-team field.

    ``strengths`` maps a seed to its yards; higher yards score higher, so a
    low seed with big yards is an upset pick. ``complete=False`` leaves the
    field one seed short.
    """
    values = dict(strengths or default_strengths())
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    teams: dict[int, TeamSeason] = {}
    scores: dict[str, tuple[float, float]] = {}
    for seed in range(1, 13):
        name = f"Seed{seed}"
        team_season = TeamSeasonFactory.create(
            season_id=SEASON, team=TeamFactory.create(school=name)
        )
        fixture.teams[name] = team_season
        teams[seed] = team_season
        scores[name] = (values[seed], float(seed))
    add_game(fixture, 1, week_start(1), scores)
    snapshot = snapshot_config(fixture.config)
    owner = UserFactory.create()
    model = PredictiveModelFactory.create(
        owner=owner, config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    field = make_field(teams, complete=complete)
    return BracketWorld(fixture, owner, model, field, teams)


def make_field(
    teams: Mapping[int, TeamSeason],
    *,
    lock_at: datetime = LOCK_AT,
    complete: bool = True,
) -> PlayoffField:
    """Store a 12-team field from ``teams`` (seed to team season)."""
    field = PlayoffField.objects.create(
        season_id=SEASON, format_slug="cfp-12", lock_at=lock_at
    )
    for seed, team_season in teams.items():
        if not complete and seed == 12:
            continue
        PlayoffSeed.objects.create(field=field, seed=seed, team_season=team_season)
    return field


def playoff_game(
    home: TeamSeason,
    away: TeamSeason,
    *,
    start: datetime,
    home_points: int | None = None,
    away_points: int | None = None,
) -> Game:
    """Create a postseason game; with scores it is completed."""
    done = home_points is not None and away_points is not None
    return GameFactory.create(
        season_id=SEASON,
        season_type=SeasonType.POSTSEASON,
        week=1,
        start_date=start,
        home_team_season=home,
        away_team_season=away,
        home_points=home_points,
        away_points=away_points,
        completed=done,
    )
