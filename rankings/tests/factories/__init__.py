"""factory_boy factories for the rankings app, one module per model."""

from rankings.tests.factories.ballot import BallotFactory
from rankings.tests.factories.consensus_source import ConsensusSourceFactory
from rankings.tests.factories.group_poll import (
    GroupPollBallotFactory,
    GroupPollEntryFactory,
    GroupPollPickFactory,
    GroupPollReleaseFactory,
)
from rankings.tests.factories.manual_ranking_entry import ManualRankingEntryFactory
from rankings.tests.factories.points_rule import PointsRuleFactory
from rankings.tests.factories.ranking_component import RankingComponentFactory
from rankings.tests.factories.ranking_config import RankingConfigFactory
from rankings.tests.factories.ranking_stage import (
    RankingStageFactory,
    StageTermFactory,
)

__all__ = [
    "BallotFactory",
    "ConsensusSourceFactory",
    "GroupPollBallotFactory",
    "GroupPollEntryFactory",
    "GroupPollPickFactory",
    "GroupPollReleaseFactory",
    "ManualRankingEntryFactory",
    "PointsRuleFactory",
    "RankingComponentFactory",
    "RankingConfigFactory",
    "RankingStageFactory",
    "StageTermFactory",
]
