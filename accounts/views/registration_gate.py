"""Shared base that lets a signup view in or shows why it is closed."""

import logging
from typing import Any, override

from django.http import HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.views.generic import View

from accounts.services.registration import RegistrationMode, registration_mode

logger = logging.getLogger(__name__)

CLOSED_TEMPLATE = "accounts/signup_closed.html"

DISABLED_MESSAGE = (
    "Signup is closed on this site. Ask the host if you think that is a mistake."
)
INVITE_ONLY_MESSAGE = (
    "You need an invite to join this site. Ask a member for an invite link."
)


class RegistrationGatedView(View):
    """Check ``REGISTRATION_MODE`` before every method, so POSTs are gated too.

    Subclasses mix this in ahead of their other view classes and say which modes let the page through with ``is_allowed``. A
    refused request gets a 403 page that explains why in the host's terms.
    """

    def is_allowed(self, mode: RegistrationMode) -> bool:
        """Return whether the page works in ``mode``."""
        raise NotImplementedError

    def closed_response(
        self, request: HttpRequest, mode: RegistrationMode
    ) -> HttpResponse:
        """Render the 403 page for a refused ``mode``."""
        message = (
            DISABLED_MESSAGE
            if mode is RegistrationMode.DISABLED
            else INVITE_ONLY_MESSAGE
        )
        logger.info("Signup page refused in %s mode", mode.value)
        response = TemplateResponse(
            request, CLOSED_TEMPLATE, {"message": message}, status=403
        )
        return response.render()

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Refuse the request when the mode does not allow this page."""
        mode = registration_mode()
        if not self.is_allowed(mode):
            return self.closed_response(request, mode)
        return super().dispatch(request, *args, **kwargs)
