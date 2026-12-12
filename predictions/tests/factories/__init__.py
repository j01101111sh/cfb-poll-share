"""factory_boy factories for the predictions app, one module per model."""

from predictions.tests.factories.bracket import BracketFactory, BracketPickFactory
from predictions.tests.factories.grade_audit_event import GradeAuditEventFactory
from predictions.tests.factories.grade_result import GradeResultFactory
from predictions.tests.factories.graded_score import GradedScoreFactory
from predictions.tests.factories.human_bracket import (
    HumanBracketFactory,
    HumanBracketPickFactory,
)
from predictions.tests.factories.lock_sweep_run import LockSweepRunFactory
from predictions.tests.factories.missed_lock import MissedLockFactory
from predictions.tests.factories.model_audit_event import ModelAuditEventFactory
from predictions.tests.factories.model_comment import (
    ModelCommentFactory,
    ModelCommentReportFactory,
)
from predictions.tests.factories.model_season_summary import ModelSeasonSummaryFactory
from predictions.tests.factories.model_week_summary import ModelWeekSummaryFactory
from predictions.tests.factories.pick import PickFactory
from predictions.tests.factories.playoff_field import (
    PlayoffFieldFactory,
    PlayoffSeedFactory,
)
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from predictions.tests.factories.season_projection import SeasonProjectionFactory
from predictions.tests.factories.team_score_snapshot import TeamScoreSnapshotFactory

__all__ = [
    "BracketFactory",
    "BracketPickFactory",
    "GradeAuditEventFactory",
    "GradeResultFactory",
    "GradedScoreFactory",
    "HumanBracketFactory",
    "HumanBracketPickFactory",
    "LockSweepRunFactory",
    "MissedLockFactory",
    "ModelAuditEventFactory",
    "ModelCommentFactory",
    "ModelCommentReportFactory",
    "ModelSeasonSummaryFactory",
    "ModelWeekSummaryFactory",
    "PickFactory",
    "PlayoffFieldFactory",
    "PlayoffSeedFactory",
    "PredictiveModelFactory",
    "SeasonProjectionFactory",
    "TeamScoreSnapshotFactory",
]
