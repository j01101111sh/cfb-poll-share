"""Root URL configuration.

See https://docs.djangoproject.com/en/6.1/topics/http/urls/ for how
``urlpatterns`` routes URLs to views. Each app adds its own URLconf here with
``include()``.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts.views.setup import SetupView

urlpatterns = [
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    path("setup/", SetupView.as_view(), name="setup"),
    path("accounts/", include("accounts.urls")),
    path("forum/", include("forum.urls")),
    path("", include("rankings.urls")),
    path("", include("predictions.urls")),
    path("", include("stats.urls")),
    path("", include("core.urls")),
]

# Development only: config.settings.dev is the one module that installs it.
if "debug_toolbar" in settings.INSTALLED_APPS:
    urlpatterns.insert(0, path("__debug__/", include("debug_toolbar.urls")))
