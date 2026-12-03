"""Invite link page, gated by the registration mode.

The invite model and redemption arrive with E4-05 and E4-07. Until then no
token is valid, so an allowed request gets the "link not valid" page. The gate
is the part that matters here: ``disabled`` mode refuses the link outright.
"""

from typing import Any, override

from django.http import HttpRequest, HttpResponse
from django.views.generic import TemplateView

from accounts.services.registration import RegistrationMode, invite_redemption_allowed
from accounts.views.registration_gate import RegistrationGatedView


class InviteView(RegistrationGatedView, TemplateView):
    """Show what an invite link does, unless invites are switched off."""

    template_name = "accounts/invite_invalid.html"

    @override
    def is_allowed(self, mode: RegistrationMode) -> bool:
        """Invite links work in every mode except ``disabled``."""
        return invite_redemption_allowed(mode)

    @override
    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Answer 404, because no invite exists to redeem yet."""
        return self.render_to_response(self.get_context_data(**kwargs), status=404)
