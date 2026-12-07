"""Factory for team score snapshots."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from predictions.models import TeamScoreSnapshot
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.tests.factories import GameFactory


class TeamScoreSnapshotFactory(DjangoModelFactory[TeamScoreSnapshot]):
    """Build a snapshot of the home team of a new game, with a score of 0.5."""

    class Meta:
        """Factory options."""

        model = TeamScoreSnapshot

    model = factory.SubFactory(PredictiveModelFactory)
    game = factory.SubFactory(GameFactory)
    team_season = factory.SelfAttribute("game.home_team_season")
    score = 0.5
    components = factory.LazyFunction(lambda: {"available": []})
    cutoff = datetime(2025, 8, 29, tzinfo=UTC)
