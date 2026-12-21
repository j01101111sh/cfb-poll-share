"""URLs served by the core app."""

from django.urls import path

from core.views.favicon import FaviconView
from core.views.favorite import FavoriteSetView
from core.views.home import HomeView
from core.views.ops_api_calls import (
    OpsApiCallBodyView,
    OpsApiCallsView,
    OpsApiCallView,
)
from core.views.ops_dashboard import OpsDashboardView, OpsPanelView
from core.views.ops_quality import OpsQualityIndexView, OpsQualityView
from core.views.ops_quota_check import OpsQuotaCheckView
from core.views.ops_sync_backfill import OpsBackfillView
from core.views.ops_sync_cancel import OpsSyncCancelView
from core.views.ops_sync_manual import OpsManualSyncView
from core.views.ops_sync_page import OpsSyncRunningView, OpsSyncView
from core.views.ops_sync_restart import OpsSyncRestartView
from core.views.ops_sync_run import OpsSyncCallView, OpsSyncRunView
from core.views.ops_webhooks import (
    OpsWebhookDeleteView,
    OpsWebhookFormView,
    OpsWebhooksView,
    OpsWebhookTestView,
)
from core.views.ui_kit import UiKitView
from core.views.web_manifest import WebManifestView

app_name = "core"

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("favorites/", FavoriteSetView.as_view(), name="favorite-set"),
    path("ops/", OpsDashboardView.as_view(), name="ops-dashboard"),
    path("ops/panels/<slug:panel>/", OpsPanelView.as_view(), name="ops-panel"),
    path("ops/quota/check/", OpsQuotaCheckView.as_view(), name="ops-quota-check"),
    path("ops/api-calls/", OpsApiCallsView.as_view(), name="ops-api-calls"),
    path("ops/api-calls/<int:pk>/", OpsApiCallView.as_view(), name="ops-api-call"),
    path(
        "ops/api-calls/<int:pk>/body.json",
        OpsApiCallBodyView.as_view(),
        name="ops-api-call-body",
    ),
    path("ops/quality/", OpsQualityIndexView.as_view(), name="ops-quality-index"),
    path("ops/quality/<slug:check>/", OpsQualityView.as_view(), name="ops-quality"),
    path("ops/webhooks/", OpsWebhooksView.as_view(), name="ops-webhooks"),
    path("ops/webhooks/new/", OpsWebhookFormView.as_view(), name="ops-webhook-new"),
    path(
        "ops/webhooks/<int:pk>/",
        OpsWebhookFormView.as_view(),
        name="ops-webhook-edit",
    ),
    path(
        "ops/webhooks/<int:pk>/delete/",
        OpsWebhookDeleteView.as_view(),
        name="ops-webhook-delete",
    ),
    path(
        "ops/webhooks/<int:pk>/test/",
        OpsWebhookTestView.as_view(),
        name="ops-webhook-test",
    ),
    path("ops/sync/", OpsSyncView.as_view(), name="ops-sync"),
    path("ops/sync/running/", OpsSyncRunningView.as_view(), name="ops-sync-running"),
    path("ops/sync/manual/", OpsManualSyncView.as_view(), name="ops-sync-manual"),
    path("ops/sync/backfill/", OpsBackfillView.as_view(), name="ops-sync-backfill"),
    path("ops/sync/runs/<int:pk>/", OpsSyncRunView.as_view(), name="ops-sync-run"),
    path(
        "ops/sync/runs/<int:pk>/restart/",
        OpsSyncRestartView.as_view(),
        name="ops-sync-restart",
    ),
    path(
        "ops/sync/runs/<int:pk>/calls/<int:call_pk>/",
        OpsSyncCallView.as_view(),
        name="ops-sync-call",
    ),
    path("ops/sync/cancel/", OpsSyncCancelView.as_view(), name="ops-sync-cancel"),
    path("favicon.ico", FaviconView.as_view(), name="favicon"),
    path("site.webmanifest", WebManifestView.as_view(), name="web-manifest"),
    path("ui-kit/", UiKitView.as_view(), name="ui-kit"),
]
