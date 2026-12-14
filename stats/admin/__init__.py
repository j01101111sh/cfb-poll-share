"""Admin registrations for the stats app, one module per model."""

from stats.admin.api_call_log import ApiCallLogAdmin
from stats.admin.betting_line import BettingLineAdmin
from stats.admin.cfbd_quota_state import CfbdQuotaStateAdmin
from stats.admin.conference import ConferenceAdmin
from stats.admin.data_quality_finding import DataQualityFindingAdmin
from stats.admin.game import GameAdmin
from stats.admin.kickoff_change import KickoffChangeAdmin
from stats.admin.leaderboard_column_preference import LeaderboardColumnPreferenceAdmin
from stats.admin.player import PlayerAdmin
from stats.admin.player_game_stat import PlayerGameStatAdmin
from stats.admin.player_season import PlayerSeasonAdmin
from stats.admin.player_season_stat import PlayerSeasonStatAdmin
from stats.admin.poll import PollAdmin
from stats.admin.poll_entry import PollEntryAdmin
from stats.admin.quota_snapshot import QuotaSnapshotAdmin
from stats.admin.raw_body import RawBodyAdmin
from stats.admin.raw_response import RawResponseAdmin
from stats.admin.saved_leaderboard_view import SavedLeaderboardViewAdmin
from stats.admin.season import SeasonAdmin
from stats.admin.stat_definition import StatDefinitionAdmin
from stats.admin.sync_run import SyncRunAdmin
from stats.admin.team import TeamAdmin
from stats.admin.team_game_stat import TeamGameStatAdmin
from stats.admin.team_rating import TeamRatingAdmin
from stats.admin.team_season import TeamSeasonAdmin
from stats.admin.team_season_stat import TeamSeasonStatAdmin

__all__ = [
    "ApiCallLogAdmin",
    "BettingLineAdmin",
    "CfbdQuotaStateAdmin",
    "ConferenceAdmin",
    "DataQualityFindingAdmin",
    "GameAdmin",
    "KickoffChangeAdmin",
    "LeaderboardColumnPreferenceAdmin",
    "PlayerAdmin",
    "PlayerGameStatAdmin",
    "PlayerSeasonAdmin",
    "PlayerSeasonStatAdmin",
    "PollAdmin",
    "PollEntryAdmin",
    "QuotaSnapshotAdmin",
    "RawBodyAdmin",
    "RawResponseAdmin",
    "SavedLeaderboardViewAdmin",
    "SeasonAdmin",
    "StatDefinitionAdmin",
    "SyncRunAdmin",
    "TeamAdmin",
    "TeamGameStatAdmin",
    "TeamRatingAdmin",
    "TeamSeasonAdmin",
    "TeamSeasonStatAdmin",
]
