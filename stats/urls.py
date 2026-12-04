"""URLs served by the stats app."""

from django.urls import path

from stats.views.team_logo import TeamLogoView

app_name = "stats"

urlpatterns = [
    path("team-logos/<int:cfbd_id>/", TeamLogoView.as_view(), name="team-logo"),
]
