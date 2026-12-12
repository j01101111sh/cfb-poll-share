"""Models for the stats app, one module per model."""

from stats.models.api_call_log import ApiCallLog
from stats.models.betting_line import BettingLine
from stats.models.cfbd_quota_state import CfbdQuotaState
from stats.models.conference import Classification, Conference
from stats.models.data_quality_finding import DataQualityFinding
from stats.models.game import Game, SeasonType
from stats.models.kickoff_change import KickoffChange
from stats.models.leaderboard_column_preference import (
    LeaderboardBoard,
    LeaderboardColumnPreference,
)
from stats.models.player import Player
from stats.models.player_game_stat import PlayerGameStat
from stats.models.player_season import PlayerSeason
from stats.models.player_season_stat import PlayerSeasonStat
from stats.models.poll import Poll, PollType
from stats.models.poll_entry import PollEntry
from stats.models.quota_snapshot import QuotaSnapshot
from stats.models.raw_body import RawBody
from stats.models.raw_response import RawResponse
from stats.models.saved_leaderboard_view import SavedLeaderboardView
from stats.models.season import Season
from stats.models.stat_definition import (
    SampleBasis,
    StatCategory,
    StatDefinition,
    StatEntity,
    StatUnit,
)
from stats.models.sync_run import SyncRun
from stats.models.team import Team
from stats.models.team_game_stat import TeamGameStat
from stats.models.team_rating import RatingSystem, TeamRating
from stats.models.team_season import TeamSeason
from stats.models.team_season_stat import TeamSeasonStat

__all__ = [
    "ApiCallLog",
    "BettingLine",
    "CfbdQuotaState",
    "Classification",
    "Conference",
    "DataQualityFinding",
    "Game",
    "KickoffChange",
    "LeaderboardBoard",
    "LeaderboardColumnPreference",
    "Player",
    "PlayerGameStat",
    "PlayerSeason",
    "PlayerSeasonStat",
    "Poll",
    "PollEntry",
    "PollType",
    "QuotaSnapshot",
    "RatingSystem",
    "RawBody",
    "RawResponse",
    "SampleBasis",
    "SavedLeaderboardView",
    "Season",
    "SeasonType",
    "StatCategory",
    "StatDefinition",
    "StatEntity",
    "StatUnit",
    "SyncRun",
    "Team",
    "TeamGameStat",
    "TeamRating",
    "TeamSeason",
    "TeamSeasonStat",
]
