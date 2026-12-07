"""URLs served by the predictions app."""

from django.urls import path

from predictions.views.classify import ClassifyRankingView

app_name = "predictions"

urlpatterns = [
    path(
        "rankings/<slug:slug>/make-predictive/",
        ClassifyRankingView.as_view(),
        name="classify",
    ),
]
