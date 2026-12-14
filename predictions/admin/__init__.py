"""Admin registrations for the predictions app, one module per model."""

from predictions.admin.bracket import BracketAdmin
from predictions.admin.bracket_pick import BracketPickAdmin
from predictions.admin.grade_result import (
    GradeAuditEventAdmin,
    GradeResultAdmin,
    ReadOnlyAdmin,
)
from predictions.admin.graded_score import GradedScoreAdmin
from predictions.admin.human_bracket import HumanBracketAdmin
from predictions.admin.human_bracket_pick import HumanBracketPickAdmin
from predictions.admin.lock_sweep_run import LockSweepRunAdmin
from predictions.admin.missed_lock import MissedLockAdmin
from predictions.admin.model_audit_event import ModelAuditEventAdmin
from predictions.admin.model_comment import ModelCommentAdmin
from predictions.admin.model_comment_report import ModelCommentReportAdmin
from predictions.admin.model_season_summary import ModelSeasonSummaryAdmin
from predictions.admin.model_week_summary import ModelWeekSummaryAdmin
from predictions.admin.pick import PickAdmin
from predictions.admin.playoff_field import PlayoffFieldAdmin
from predictions.admin.playoff_seed import PlayoffSeedAdmin
from predictions.admin.predictive_model import PredictiveModelAdmin
from predictions.admin.season_projection import SeasonProjectionAdmin
from predictions.admin.team_score_snapshot import TeamScoreSnapshotAdmin

__all__ = [
    "BracketAdmin",
    "BracketPickAdmin",
    "GradeAuditEventAdmin",
    "GradeResultAdmin",
    "GradedScoreAdmin",
    "HumanBracketAdmin",
    "HumanBracketPickAdmin",
    "LockSweepRunAdmin",
    "MissedLockAdmin",
    "ModelAuditEventAdmin",
    "ModelCommentAdmin",
    "ModelCommentReportAdmin",
    "ModelSeasonSummaryAdmin",
    "ModelWeekSummaryAdmin",
    "PickAdmin",
    "PlayoffFieldAdmin",
    "PlayoffSeedAdmin",
    "PredictiveModelAdmin",
    "ReadOnlyAdmin",
    "SeasonProjectionAdmin",
    "TeamScoreSnapshotAdmin",
]
