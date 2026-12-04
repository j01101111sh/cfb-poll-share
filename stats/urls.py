"""URLs served by the stats app."""

from django.urls import path

from stats.views.search import SearchView
from stats.views.team_leaderboard import TeamLeaderboardView
from stats.views.team_logo import TeamLogoView

app_name = "stats"

urlpatterns = [
    path("leaderboards/", TeamLeaderboardView.as_view(), name="leaderboards"),
    path("search/", SearchView.as_view(), name="search"),
    path("team-logos/<int:cfbd_id>/", TeamLogoView.as_view(), name="team-logo"),
]
