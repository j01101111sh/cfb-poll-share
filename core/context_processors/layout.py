"""Context every page needs to render the base layout."""

from django.conf import settings
from django.http import HttpRequest

from core.services.navigation import NavItem, build_nav


def layout(request: HttpRequest) -> dict[str, str | list[NavItem]]:
    """Add the site's display name and the primary navigation links.

    A view can pass its own ``primary_nav`` to replace the links, because view
    context takes precedence over context processors.
    """
    return {
        "site_name": settings.SITE_NAME,
        "primary_nav": build_nav(request.path),
    }
