"""URLs served by the predictions app."""

from django.urls import path

from predictions.views.bracket_detail import BracketDetailView
from predictions.views.bracket_new import NewBracketView
from predictions.views.bracket_settings import BracketSettingsView
from predictions.views.brackets_index import BracketsIndexView
from predictions.views.classify import ClassifyRankingView
from predictions.views.fork import ForkModelView
from predictions.views.game_log import GameLogView
from predictions.views.game_log_export import GameLogExportView
from predictions.views.leaderboard import LeaderboardView
from predictions.views.model_detail import ModelDetailView
from predictions.views.playoff_field import PlayoffFieldView
from predictions.views.playoff_field_edit import PlayoffFieldEditView
from predictions.views.simulation_result import SimulationResultView
from predictions.views.simulation_start import StartSimulationView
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
    path(
        "models/<slug:slug>/simulate/",
        StartSimulationView.as_view(),
        name="simulate",
    ),
    path(
        "models/<slug:slug>/simulations/<str:run_id>/",
        SimulationResultView.as_view(),
        name="simulation",
    ),
    path("brackets/", BracketsIndexView.as_view(), name="brackets"),
    path(
        "brackets/field/edit/",
        PlayoffFieldEditView.as_view(),
        name="bracket-field-edit",
    ),
    path(
        "brackets/field/<int:season>/<slug:format_slug>/",
        PlayoffFieldView.as_view(),
        name="bracket-field",
    ),
    path(
        "brackets/field/<int:season>/<slug:format_slug>/new/",
        NewBracketView.as_view(),
        name="bracket-new",
    ),
    path("brackets/<slug:slug>/", BracketDetailView.as_view(), name="bracket"),
    path(
        "brackets/<slug:slug>/settings/",
        BracketSettingsView.as_view(),
        name="bracket-settings",
    ),
]
