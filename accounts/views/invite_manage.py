"""List invites and create new ones, for people who may manage invites."""

from typing import Any, override

from django.contrib.auth.mixins import UserPassesTestMixin
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.generic import FormView

from accounts.forms.invite import InviteForm
from accounts.models import User
from accounts.services.invite_management import (
    can_manage_invites,
    invite_status,
    issue_invite,
    list_invites,
    never_expires,
)
from accounts.services.invites import IssuedInvite
from accounts.services.registration import invite_redemption_allowed, registration_mode


class InviteManageView(UserPassesTestMixin, FormView[InviteForm]):
    """Show the invite list and the create form.

    A valid POST answers with the page itself (no redirect) so the new link can
    be shown once; the token is never stored anywhere that a reload could read.
    Anonymous visitors go to sign-in; signed-in people without the permission
    get a 403.
    """

    form_class = InviteForm
    template_name = "accounts/invites.html"
    issued: IssuedInvite | None = None

    @override
    def test_func(self) -> bool:
        """Allow only people with the manage-invites permission."""
        user = self.request.user
        return isinstance(user, User) and can_manage_invites(user)

    @override
    def form_valid(self, form: InviteForm) -> HttpResponse:
        """Create the invite and re-render the page with its link."""
        user = self.request.user
        assert isinstance(user, User)  # nosec B101  # test_func ran
        self.issued = issue_invite(
            user,
            preset=form.cleaned_data["expiry"],
            max_uses=form.cleaned_data["max_uses"],
            note=form.cleaned_data["note"],
        )
        # A fresh form, so the next invite does not inherit the last one's note.
        return self.render_to_response(self.get_context_data(form=InviteForm()))

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the invite rows, the one-time link and the registration notice."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        assert isinstance(user, User)  # nosec B101  # test_func ran
        now = timezone.now()
        context["rows"] = [
            {
                "invite": invite,
                "status": invite_status(invite, now),
                "never": never_expires(invite),
            }
            for invite in list_invites(user)
        ]
        context["issued"] = self.issued
        context["redemption_closed"] = not invite_redemption_allowed(
            registration_mode()
        )
        return context

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Keep every response, which may hold a live token, out of caches."""
        response = super().dispatch(request, *args, **kwargs)
        add_never_cache_headers(response)
        return response
