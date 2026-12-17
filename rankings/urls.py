"""URLs served by the rankings app."""

from django.urls import path

from rankings.views.adjusted import AdjustRankingView, StartAdjustedView
from rankings.views.bcs import BcsComparisonView
from rankings.views.builder import RankingBuilderView
from rankings.views.builder_preview import RankingPreviewView
from rankings.views.compare import RankingCompareView
from rankings.views.consensus import ConsensusRankingView
from rankings.views.detail import RankingDetailView
from rankings.views.export import RankingExportView
from rankings.views.fork import RankingForkView
from rankings.views.formula import FormulaPreviewView, FormulaRankingView
from rankings.views.gallery import RankingGalleryView
from rankings.views.group_poll import GroupPollView
from rankings.views.group_poll_ballot import GroupPollBallotView
from rankings.views.group_poll_post import GroupPollPostView
from rankings.views.image import RankingImageView
from rankings.views.legacy_redirect import RankingLegacyRedirectView
from rankings.views.manual import ManualRankingView
from rankings.views.points import PointsPreviewView, PointsRankingView
from rankings.views.recipe_export import RankingRecipeView
from rankings.views.recipe_import import RecipeImportView
from rankings.views.reddit import RankingRedditView
from rankings.views.stability import RankingStabilityView
from rankings.views.stages import StagePreviewView, StageRankingView
from rankings.views.stat_explorer import StatExplorerView

app_name = "rankings"

urlpatterns = [
    path("rankings/", RankingGalleryView.as_view(), name="index"),
    # Fixed paths come before the slug route so "new" is never read as a slug.
    path("rankings/new/", RankingBuilderView.as_view(), name="new"),
    path("rankings/new/manual/", ManualRankingView.as_view(), name="new_manual"),
    path("rankings/new/points/", PointsRankingView.as_view(), name="new_points"),
    path("rankings/new/formula/", FormulaRankingView.as_view(), name="new_formula"),
    path("rankings/new/stages/", StageRankingView.as_view(), name="new_stages"),
    path(
        "rankings/new/consensus/",
        ConsensusRankingView.as_view(),
        name="new_consensus",
    ),
    path("rankings/new/import/", RecipeImportView.as_view(), name="import_recipe"),
    path("rankings/bcs/", BcsComparisonView.as_view(), name="bcs"),
    path("rankings/compare/", RankingCompareView.as_view(), name="compare"),
    path("rankings/preview/", RankingPreviewView.as_view(), name="preview"),
    path(
        "rankings/preview/points/",
        PointsPreviewView.as_view(),
        name="preview_points",
    ),
    path(
        "rankings/preview/formula/",
        FormulaPreviewView.as_view(),
        name="preview_formula",
    ),
    path(
        "rankings/preview/stages/",
        StagePreviewView.as_view(),
        name="preview_stages",
    ),
    path("stat/<str:key>/", StatExplorerView.as_view(), name="stat"),
    path("r/<slug:slug>/", RankingDetailView.as_view(), name="detail"),
    path("r/<slug:slug>/export/", RankingExportView.as_view(), name="export"),
    path("r/<slug:slug>/recipe/", RankingRecipeView.as_view(), name="recipe"),
    path("r/<slug:slug>/stability/", RankingStabilityView.as_view(), name="stability"),
    path("r/<slug:slug>/image/", RankingImageView.as_view(), name="image"),
    path("r/<slug:slug>/reddit/", RankingRedditView.as_view(), name="reddit"),
    path("group-poll/", GroupPollView.as_view(), name="group_poll"),
    path(
        "group-poll/ballot/",
        GroupPollBallotView.as_view(),
        name="group_poll_ballot",
    ),
    path("group-poll/post/", GroupPollPostView.as_view(), name="group_poll_post"),
    path("rankings/<slug:slug>/", RankingLegacyRedirectView.as_view(), name="legacy"),
    path("rankings/<slug:slug>/edit/", RankingBuilderView.as_view(), name="edit"),
    path(
        "rankings/<slug:slug>/formula/",
        FormulaRankingView.as_view(),
        name="edit_formula",
    ),
    path(
        "rankings/<slug:slug>/order/", ManualRankingView.as_view(), name="edit_manual"
    ),
    path(
        "rankings/<slug:slug>/points/", PointsRankingView.as_view(), name="edit_points"
    ),
    path(
        "rankings/<slug:slug>/stages/",
        StageRankingView.as_view(),
        name="edit_stages",
    ),
    path(
        "rankings/<slug:slug>/combine/",
        ConsensusRankingView.as_view(),
        name="edit_consensus",
    ),
    path(
        "rankings/<slug:slug>/adjust/start/",
        StartAdjustedView.as_view(),
        name="adjust_start",
    ),
    path("rankings/<slug:slug>/adjust/", AdjustRankingView.as_view(), name="adjust"),
    path("rankings/<slug:slug>/fork/", RankingForkView.as_view(), name="fork"),
]
