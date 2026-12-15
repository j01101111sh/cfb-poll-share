"""Context every page needs to render the base layout."""

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest

from core.services.navigation import NavItem, build_nav
from core.services.ops_dashboard import can_view_ops_dashboard


def layout(request: HttpRequest) -> dict[str, str | list[NavItem]]:
    """Add the site's display name, docs address and the primary navigation links.

    A view can pass its own ``primary_nav`` to replace the links, because view
    context takes precedence over context processors.
    """
    # Same rule as the ops pages themselves: active staff only.
    # Tests build bare requests, so fall back to an anonymous visitor.
    is_staff = can_view_ops_dashboard(getattr(request, "user", AnonymousUser()))
    return {
        "site_name": settings.SITE_NAME,
        "docs_url": settings.DOCS_URL,
        "primary_nav": build_nav(request.path, is_staff=is_staff),
    }
