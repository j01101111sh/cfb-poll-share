"""URLs served by the stats app."""

from django.urls import path

from stats.views.player_leaderboard import PlayerLeaderboardView
from stats.views.save_columns import SaveColumnsView
from stats.views.search import SearchView
from stats.views.team_leaderboard import TeamLeaderboardView
from stats.views.team_logo import TeamLogoView

app_name = "stats"

urlpatterns = [
    path("leaderboards/", TeamLeaderboardView.as_view(), name="leaderboards"),
    path(
        "leaderboards/players/",
        PlayerLeaderboardView.as_view(),
        name="player-leaderboards",
    ),
    path("leaderboards/columns/", SaveColumnsView.as_view(), name="save-columns"),
    path("search/", SearchView.as_view(), name="search"),
    path("team-logos/<int:cfbd_id>/", TeamLogoView.as_view(), name="team-logo"),
]
