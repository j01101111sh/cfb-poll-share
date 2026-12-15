"""Admin registrations for the rankings app, one module per model."""

from rankings.admin.ballot import BallotAdmin
from rankings.admin.consensus_source import ConsensusSourceAdmin
from rankings.admin.group_poll_ballot import GroupPollBallotAdmin
from rankings.admin.group_poll_entry import GroupPollEntryAdmin
from rankings.admin.group_poll_pick import GroupPollPickAdmin
from rankings.admin.group_poll_release import GroupPollReleaseAdmin
from rankings.admin.manual_ranking_entry import ManualRankingEntryAdmin
from rankings.admin.points_rule import PointsRuleAdmin
from rankings.admin.ranking_component import RankingComponentAdmin
from rankings.admin.ranking_config import RankingConfigAdmin
from rankings.admin.ranking_stage import RankingStageAdmin
from rankings.admin.stage_term import StageTermAdmin

__all__ = [
    "BallotAdmin",
    "ConsensusSourceAdmin",
    "GroupPollBallotAdmin",
    "GroupPollEntryAdmin",
    "GroupPollPickAdmin",
    "GroupPollReleaseAdmin",
    "ManualRankingEntryAdmin",
    "PointsRuleAdmin",
    "RankingComponentAdmin",
    "RankingConfigAdmin",
    "RankingStageAdmin",
    "StageTermAdmin",
]
