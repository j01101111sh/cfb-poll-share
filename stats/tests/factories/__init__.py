"""factory_boy factories for the stats app, one module per model."""

from stats.tests.factories.api_call_log import ApiCallLogFactory
from stats.tests.factories.betting_line import BettingLineFactory
from stats.tests.factories.cfbd_quota_state import CfbdQuotaStateFactory
from stats.tests.factories.conference import ConferenceFactory
from stats.tests.factories.data_quality_finding import DataQualityFindingFactory
from stats.tests.factories.game import GameFactory
from stats.tests.factories.kickoff_change import KickoffChangeFactory
from stats.tests.factories.leaderboard_column_preference import (
    LeaderboardColumnPreferenceFactory,
)
from stats.tests.factories.player import PlayerFactory
from stats.tests.factories.player_game_stat import PlayerGameStatFactory
from stats.tests.factories.player_season import PlayerSeasonFactory
from stats.tests.factories.player_season_stat import PlayerSeasonStatFactory
from stats.tests.factories.poll import PollFactory
from stats.tests.factories.poll_entry import PollEntryFactory
from stats.tests.factories.quota_snapshot import QuotaSnapshotFactory
from stats.tests.factories.raw_body import RawBodyFactory
from stats.tests.factories.raw_response import RawResponseFactory
from stats.tests.factories.saved_leaderboard_view import SavedLeaderboardViewFactory
from stats.tests.factories.season import SeasonFactory
from stats.tests.factories.stat_definition import StatDefinitionFactory
from stats.tests.factories.sync_run import SyncRunFactory
from stats.tests.factories.team import TeamFactory
from stats.tests.factories.team_game_stat import TeamGameStatFactory
from stats.tests.factories.team_rating import TeamRatingFactory
from stats.tests.factories.team_season import TeamSeasonFactory
from stats.tests.factories.team_season_stat import TeamSeasonStatFactory

__all__ = [
    "ApiCallLogFactory",
    "BettingLineFactory",
    "CfbdQuotaStateFactory",
    "ConferenceFactory",
    "DataQualityFindingFactory",
    "GameFactory",
    "KickoffChangeFactory",
    "LeaderboardColumnPreferenceFactory",
    "PlayerFactory",
    "PlayerGameStatFactory",
    "PlayerSeasonFactory",
    "PlayerSeasonStatFactory",
    "PollEntryFactory",
    "PollFactory",
    "QuotaSnapshotFactory",
    "RawBodyFactory",
    "RawResponseFactory",
    "SavedLeaderboardViewFactory",
    "SeasonFactory",
    "StatDefinitionFactory",
    "SyncRunFactory",
    "TeamFactory",
    "TeamGameStatFactory",
    "TeamRatingFactory",
    "TeamSeasonFactory",
    "TeamSeasonStatFactory",
]
