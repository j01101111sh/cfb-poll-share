"""URLs served by the core app."""

from django.urls import path

from core.views.ops_dashboard import OpsDashboardView, OpsPanelView
from core.views.ui_kit import UiKitView

app_name = "core"

urlpatterns = [
    path("ops/", OpsDashboardView.as_view(), name="ops-dashboard"),
    path("ops/panels/<slug:panel>/", OpsPanelView.as_view(), name="ops-panel"),
    path("ui-kit/", UiKitView.as_view(), name="ui-kit"),
]
