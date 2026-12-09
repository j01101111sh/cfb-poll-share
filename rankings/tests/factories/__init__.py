"""factory_boy factories for the rankings app, one module per model."""

from rankings.tests.factories.consensus_source import ConsensusSourceFactory
from rankings.tests.factories.manual_ranking_entry import ManualRankingEntryFactory
from rankings.tests.factories.points_rule import PointsRuleFactory
from rankings.tests.factories.ranking_component import RankingComponentFactory
from rankings.tests.factories.ranking_config import RankingConfigFactory
from rankings.tests.factories.ranking_stage import (
    RankingStageFactory,
    StageTermFactory,
)

__all__ = [
    "ConsensusSourceFactory",
    "ManualRankingEntryFactory",
    "PointsRuleFactory",
    "RankingComponentFactory",
    "RankingConfigFactory",
    "RankingStageFactory",
    "StageTermFactory",
]
