"""Sign-out."""

from typing import override

from django.contrib import messages
from django.contrib.auth.views import LogoutView as DjangoLogoutView
from django.http import HttpRequest
from django.template.response import TemplateResponse


class LogoutView(DjangoLogoutView):
    """End the session. Only POST signs out, so a link or prefetch cannot."""

    @override
    def post(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> TemplateResponse:
        """Sign out, then say so on the sign-in page."""
        response = super().post(request, *args, **kwargs)
        # The session was flushed; messages use cookie storage first, so this
        # survives the redirect.
        messages.success(request, "You are signed out.")
        return response
