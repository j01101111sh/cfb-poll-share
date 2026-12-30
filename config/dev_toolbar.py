"""When the development settings show django-debug-toolbar."""

from django.conf import settings
from django.http import HttpRequest


def show_toolbar(request: HttpRequest) -> bool:
    """Show the toolbar to every client, as long as ``DEBUG`` is on.

    Args:
        request: The request being answered. Its address is not checked, because
            behind Docker or a forwarded port it is not the developer's own.
    """
    return bool(settings.DEBUG)
