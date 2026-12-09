"""Factories for brackets and their picks."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from predictions.models import Bracket, BracketPick
from predictions.tests.factories.playoff_field import PlayoffFieldFactory
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.tests.factories import TeamSeasonFactory

LOCKED_AT = datetime(2031, 12, 17, 12, 0, tzinfo=UTC)


class BracketFactory(DjangoModelFactory[Bracket]):
    """Build a locked, pick-less bracket for a new model and field."""

    class Meta:
        """Factory options."""

        model = Bracket

    owner = factory.SubFactory(UserFactory)
    model = factory.SubFactory(PredictiveModelFactory)
    field = factory.SubFactory(PlayoffFieldFactory)
    version = 1
    slug = factory.Sequence(lambda n: f"bracket-{n}")
    name = factory.Sequence(lambda n: f"Bracket {n}")
    format_snapshot = factory.LazyFunction(dict)
    seeds = factory.LazyFunction(dict)
    cutoff = LOCKED_AT
    k = 10.0
    sigma = 13.5
    hfa_points = 2.5
    locked_at = LOCKED_AT


class BracketPickFactory(DjangoModelFactory[BracketPick]):
    """Build a first-round pick: seed 5 at home, seed 12 away, home picked."""

    class Meta:
        """Factory options."""

        model = BracketPick

    bracket = factory.SubFactory(BracketFactory)
    slot = "r1-5v12"
    round = 1
    home_team_season = factory.SubFactory(TeamSeasonFactory)
    away_team_season = factory.SubFactory(TeamSeasonFactory)
    home_seed = 5
    away_seed = 12
    picked_team_season = factory.SelfAttribute("home_team_season")
    home_score = 1.0
    away_score = -1.0
    margin = 7.5
    home_win_probability = 0.71
    hfa_applied = 2.5
    points = 10
