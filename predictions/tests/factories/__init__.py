"""factory_boy factories for the predictions app, one module per model."""

from predictions.tests.factories.pick import PickFactory
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from predictions.tests.factories.team_score_snapshot import TeamScoreSnapshotFactory

__all__ = ["PickFactory", "PredictiveModelFactory", "TeamScoreSnapshotFactory"]
