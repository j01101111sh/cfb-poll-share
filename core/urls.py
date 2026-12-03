"""URLs served by the core app."""

from django.urls import path

from core.views.ui_kit import UiKitView

app_name = "core"

urlpatterns = [
    path("ui-kit/", UiKitView.as_view(), name="ui-kit"),
]
