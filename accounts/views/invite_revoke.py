"""Revoke one invite."""

from typing import override

from django.contrib import messages
from django.contrib.auth.mixins import UserPassesTestMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
from django.views.generic import View

from accounts.models import User
from accounts.services.invite_management import can_manage_invites, revoke_invite


class InviteRevokeView(UserPassesTestMixin, View):
    """Revoke the invite in the URL. Only POST is defined, so a link cannot do it."""

    @override
    def test_func(self) -> bool:
        """Allow only people with the manage-invites permission."""
        user = self.request.user
        return isinstance(user, User) and can_manage_invites(user)

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Revoke the invite, then go back to the list."""
        user = request.user
        assert isinstance(user, User)  # nosec B101  # test_func ran
        if revoke_invite(user, pk) is None:
            raise Http404
        messages.success(request, "The invite was revoked.")
        response: HttpResponseRedirect = redirect("accounts:invites")
        return response
