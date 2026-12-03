"""Confirmation shown after asking for a reset email."""

from typing import Any, override

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.views.generic import TemplateView

from accounts.services.reset_email import email_reset_enabled


class PasswordResetSentView(TemplateView):
    """Say a link is on its way, if an account matched."""

    template_name = "accounts/password_reset_sent.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Tell the reader how long a link lasts."""
        context = super().get_context_data(**kwargs)
        context["hours"] = settings.PASSWORD_RESET_TIMEOUT // 3600
        return context

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Hide the page when email is not set up."""
        if not email_reset_enabled():
            raise Http404
        return super().dispatch(request, *args, **kwargs)
