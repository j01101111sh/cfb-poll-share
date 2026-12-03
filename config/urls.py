"""Root URL configuration.

See https://docs.djangoproject.com/en/6.1/topics/http/urls/ for how
``urlpatterns`` routes URLs to views. Each app adds its own URLconf here with
``include()``.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("", include("core.urls")),
]
