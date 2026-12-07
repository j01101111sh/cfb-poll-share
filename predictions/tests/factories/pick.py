"""Factory for picks."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import Pick, PickStatus
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from predictions.tests.factories.team_score_snapshot import TeamScoreSnapshotFactory
from stats.tests.factories import GameFactory


class PickFactory(DjangoModelFactory[Pick]):
    """Build a home pick with an 8.5 point margin on a new game."""

    class Meta:
        """Factory options."""

        model = Pick

    model = factory.SubFactory(PredictiveModelFactory)
    game = factory.SubFactory(GameFactory)
    status = PickStatus.PICK
    home_snapshot = factory.SubFactory(
        TeamScoreSnapshotFactory,
        model=factory.SelfAttribute("..model"),
        game=factory.SelfAttribute("..game"),
    )
    away_snapshot = factory.SubFactory(
        TeamScoreSnapshotFactory,
        model=factory.SelfAttribute("..model"),
        game=factory.SelfAttribute("..game"),
        team_season=factory.SelfAttribute("..game.away_team_season"),
    )
    margin = 8.5
    pick_home = True
    home_win_probability = 0.7355
    hfa_applied = 2.5
