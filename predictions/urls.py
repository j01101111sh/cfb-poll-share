"""URLs served by the predictions app."""

from django.urls import path

from predictions.views.classify import ClassifyRankingView
from predictions.views.fork import ForkModelView
from predictions.views.game_log import GameLogView
from predictions.views.game_log_export import GameLogExportView
from predictions.views.model_detail import ModelDetailView

app_name = "predictions"

urlpatterns = [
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
    path("models/<slug:slug>/fork/", ForkModelView.as_view(), name="fork"),
]
