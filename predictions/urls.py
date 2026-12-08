"""URLs served by the predictions app."""

from django.urls import path

from predictions.views.classify import ClassifyRankingView
from predictions.views.fork import ForkModelView
from predictions.views.game_log import GameLogView
from predictions.views.game_log_export import GameLogExportView
from predictions.views.leaderboard import LeaderboardView
from predictions.views.model_detail import ModelDetailView
from predictions.views.upcoming_picks import UpcomingPicksView

app_name = "predictions"

urlpatterns = [
    path("predictions/", LeaderboardView.as_view(), name="index"),
    path(
        "rankings/<slug:slug>/make-predictive/",
        ClassifyRankingView.as_view(),
        name="classify",
    ),
    path("models/<slug:slug>/", ModelDetailView.as_view(), name="model"),
    path("models/<slug:slug>/games/", GameLogView.as_view(), name="game-log"),
    path(
        "models/<slug:slug>/games/export/",
        GameLogExportView.as_view(),
        name="game-log-export",
    ),
    path("models/<slug:slug>/picks/", UpcomingPicksView.as_view(), name="upcoming"),
    path("models/<slug:slug>/fork/", ForkModelView.as_view(), name="fork"),
]
