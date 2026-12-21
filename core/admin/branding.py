"""Name the admin after the site, so it matches the pages visitors see (#822)."""

from django.conf import settings
from django.contrib import admin


def apply_branding() -> None:
    """Set the admin's header, tab title and index title from ``SITE_NAME``."""
    admin.site.site_header = f"{settings.SITE_NAME} admin"
    admin.site.site_title = f"{settings.SITE_NAME} admin"
    admin.site.index_title = "Data administration"
