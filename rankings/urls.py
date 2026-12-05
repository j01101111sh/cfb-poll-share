"""URLs served by the rankings app."""

from django.urls import path

from rankings.views.builder import RankingBuilderView
from rankings.views.builder_preview import RankingPreviewView
from rankings.views.detail import RankingDetailView
from rankings.views.fork import RankingForkView
from rankings.views.gallery import RankingGalleryView

app_name = "rankings"

urlpatterns = [
    path("rankings/", RankingGalleryView.as_view(), name="index"),
    # Fixed paths come before the slug route so "new" is never read as a slug.
    path("rankings/new/", RankingBuilderView.as_view(), name="new"),
    path("rankings/preview/", RankingPreviewView.as_view(), name="preview"),
    path("rankings/<slug:slug>/", RankingDetailView.as_view(), name="detail"),
    path("rankings/<slug:slug>/edit/", RankingBuilderView.as_view(), name="edit"),
    path("rankings/<slug:slug>/fork/", RankingForkView.as_view(), name="fork"),
]
