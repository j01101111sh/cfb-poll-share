"""Factory for grade results."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import GradeResult
from predictions.tests.factories.pick import PickFactory


class GradeResultFactory(DjangoModelFactory[GradeResult]):
    """Build a correct home pick graded on a 30-20 win."""

    class Meta:
        """Factory options."""

        model = GradeResult

    pick = factory.SubFactory(PickFactory)
    model = factory.SelfAttribute("pick.model")
    game = factory.SelfAttribute("pick.game")
    score_hash = "0" * 64
    home_points = 30
    away_points = 20
    actual_margin = 10
    su_correct = True
    abs_margin_error = 1.5
    brier = 0.07
    log_loss = 0.3
