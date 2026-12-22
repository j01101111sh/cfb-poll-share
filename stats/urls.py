"""URLs served by the stats app."""

from django.urls import path

from stats.views.conference_detail import ConferenceDetailView
from stats.views.conferences import ConferenceStrengthView
from stats.views.game_page import GamePageView
from stats.views.matchup import MatchupView
from stats.views.player_leaderboard import PlayerLeaderboardView
from stats.views.player_leaderboard_export import PlayerLeaderboardExportView
from stats.views.player_profile import PlayerProfileView
from stats.views.save_columns import SaveColumnsView
from stats.views.saved_views import (
    DeleteSavedViewView,
    RenameSavedViewView,
    SavedViewsListView,
    SaveViewView,
)
from stats.views.search import SearchView
from stats.views.team_game_log_export import TeamGameLogExportView
from stats.views.team_leaderboard import TeamLeaderboardView
from stats.views.team_leaderboard_export import TeamLeaderboardExportView
from stats.views.team_logo import TeamLogoView
from stats.views.team_profile import TeamProfileView

app_name = "stats"

urlpatterns = [
    path("leaderboards/", TeamLeaderboardView.as_view(), name="leaderboards"),
    path(
        "leaderboards/players/",
        PlayerLeaderboardView.as_view(),
        name="player-leaderboards",
    ),
    path(
        "leaderboards/export/",
        TeamLeaderboardExportView.as_view(),
        name="leaderboard-export",
    ),
    path(
        "leaderboards/players/export/",
        PlayerLeaderboardExportView.as_view(),
        name="player-leaderboard-export",
    ),
    path("leaderboards/columns/", SaveColumnsView.as_view(), name="save-columns"),
    path("leaderboards/views/", SavedViewsListView.as_view(), name="saved-views"),
    path("leaderboards/views/save/", SaveViewView.as_view(), name="save-view"),
    path(
        "leaderboards/views/<int:pk>/rename/",
        RenameSavedViewView.as_view(),
        name="rename-saved-view",
    ),
    path(
        "leaderboards/views/<int:pk>/delete/",
        DeleteSavedViewView.as_view(),
        name="delete-saved-view",
    ),
    path("conferences/", ConferenceStrengthView.as_view(), name="conferences"),
    path(
        "conferences/<int:pk>/",
        ConferenceDetailView.as_view(),
        name="conference-page",
    ),
    path("search/", SearchView.as_view(), name="search"),
    path("matchup/", MatchupView.as_view(), name="matchup"),
    path("teams/<int:pk>/", TeamProfileView.as_view(), name="team-profile"),
    path(
        "teams/<int:pk>/games/export/",
        TeamGameLogExportView.as_view(),
        name="team-game-log-export",
    ),
    path("games/<int:pk>/", GamePageView.as_view(), name="game-page"),
    path("teams/<str:code>/", TeamProfileView.as_view(), name="team-profile-code"),
    path(
        "teams/<str:code>/games/export/",
        TeamGameLogExportView.as_view(),
        name="team-game-log-export-code",
    ),
    path("players/<int:pk>/", PlayerProfileView.as_view(), name="player-profile"),
    path("team-logos/<int:cfbd_id>/", TeamLogoView.as_view(), name="team-logo"),
]
