"""URLs served by the predictions app."""

from django.urls import path

from predictions.views.backtest_result import BacktestResultView
from predictions.views.backtest_start import StartBacktestView
from predictions.views.bracket_detail import BracketDetailView
from predictions.views.bracket_entry_detail import BracketEntryDetailView
from predictions.views.bracket_entry_edit import BracketEntryEditView
from predictions.views.bracket_entry_settings import BracketEntrySettingsView
from predictions.views.bracket_image import BracketImageView
from predictions.views.bracket_new import NewBracketView
from predictions.views.bracket_pool import BracketPoolView
from predictions.views.bracket_settings import BracketSettingsView
from predictions.views.brackets_index import BracketsIndexView
from predictions.views.classify import ClassifyRankingView
from predictions.views.comment_moderate import ModerateCommentView
from predictions.views.comment_post import PostCommentView
from predictions.views.comments_toggle import ToggleCommentsView
from predictions.views.draft_backtest_result import DraftBacktestView
from predictions.views.draft_backtest_start import StartDraftBacktestView
from predictions.views.fork import ForkModelView
from predictions.views.game_log import GameLogView
from predictions.views.game_log_export import GameLogExportView
from predictions.views.leaderboard import LeaderboardView
from predictions.views.model_compare import ModelCompareView
from predictions.views.model_detail import ModelDetailView
from predictions.views.model_image import ModelImageView
from predictions.views.playoff_field import PlayoffFieldView
from predictions.views.playoff_field_edit import PlayoffFieldEditView
from predictions.views.projection import ProjectionView, RefreshProjectionView
from predictions.views.simulation_result import SimulationResultView
from predictions.views.simulation_start import StartSimulationView
from predictions.views.upcoming_picks import UpcomingPicksView
from predictions.views.weekly_slate import WeeklySlateRedirectView, WeeklySlateView

app_name = "predictions"

urlpatterns = [
    path("predictions/", LeaderboardView.as_view(), name="index"),
    path("predictions/week/", WeeklySlateRedirectView.as_view(), name="week-now"),
    path("predictions/week/<int:week>/", WeeklySlateView.as_view(), name="week"),
    path(
        "rankings/<slug:slug>/make-predictive/",
        ClassifyRankingView.as_view(),
        name="classify",
    ),
    path(
        "rankings/<slug:slug>/backtest/",
        StartBacktestView.as_view(),
        name="backtest-start",
    ),
    path(
        "rankings/<slug:slug>/backtests/<str:run_id>/",
        BacktestResultView.as_view(),
        name="backtest",
    ),
    path(
        "backtest/draft/",
        StartDraftBacktestView.as_view(),
        name="draft-backtest-start",
    ),
    path(
        "backtest/draft/<str:run_id>/",
        DraftBacktestView.as_view(),
        name="draft-backtest",
    ),
    # Before the slug route so "compare" is never read as a model slug.
    path("models/compare/", ModelCompareView.as_view(), name="model-compare"),
    path("models/<slug:slug>/", ModelDetailView.as_view(), name="model"),
    path("models/<slug:slug>/image/", ModelImageView.as_view(), name="model-image"),
    path("models/<slug:slug>/games/", GameLogView.as_view(), name="game-log"),
    path(
        "models/<slug:slug>/games/export/",
        GameLogExportView.as_view(),
        name="game-log-export",
    ),
    path("models/<slug:slug>/picks/", UpcomingPicksView.as_view(), name="upcoming"),
    path("models/<slug:slug>/projection/", ProjectionView.as_view(), name="projection"),
    path(
        "models/<slug:slug>/projection/refresh/",
        RefreshProjectionView.as_view(),
        name="projection-refresh",
    ),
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
    path(
        "models/<slug:slug>/comments/", PostCommentView.as_view(), name="comment-post"
    ),
    path(
        "models/<slug:slug>/comments/toggle/",
        ToggleCommentsView.as_view(),
        name="comments-toggle",
    ),
    path(
        "models/<slug:slug>/comments/<int:comment_id>/<slug:action>/",
        ModerateCommentView.as_view(),
        name="comment-action",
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
    path(
        "brackets/field/<int:season>/<slug:format_slug>/enter/",
        BracketEntryEditView.as_view(),
        name="bracket-enter",
    ),
    path(
        "brackets/field/<int:season>/<slug:format_slug>/pool/",
        BracketPoolView.as_view(),
        name="bracket-pool",
    ),
    path(
        "brackets/entries/<slug:slug>/",
        BracketEntryDetailView.as_view(),
        name="entry",
    ),
    path(
        "brackets/entries/<slug:slug>/settings/",
        BracketEntrySettingsView.as_view(),
        name="entry-settings",
    ),
    path("brackets/<slug:slug>/", BracketDetailView.as_view(), name="bracket"),
    path(
        "brackets/<slug:slug>/image/",
        BracketImageView.as_view(),
        name="bracket-image",
    ),
    path(
        "brackets/<slug:slug>/settings/",
        BracketSettingsView.as_view(),
        name="bracket-settings",
    ),
]
