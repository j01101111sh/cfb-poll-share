"""URLs served by the rankings app."""

from django.urls import path

from rankings.views.detail import RankingDetailView
from rankings.views.fork import RankingForkView
from rankings.views.gallery import RankingGalleryView

app_name = "rankings"

urlpatterns = [
    path("rankings/", RankingGalleryView.as_view(), name="index"),
    path("rankings/<slug:slug>/", RankingDetailView.as_view(), name="detail"),
    path("rankings/<slug:slug>/fork/", RankingForkView.as_view(), name="fork"),
]
