"""Invite link page: check the invite, then sign the visitor up."""

import logging
from typing import Any, override

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.views.generic import FormView

from accounts.forms.invite_signup import InviteSignupForm
from accounts.services.invites import (
    InvalidInviteError,
    find_usable_invite,
    redeem_invite,
)
from accounts.services.registration import RegistrationMode, invite_redemption_allowed
from accounts.views.registration_gate import RegistrationGatedView

logger = logging.getLogger(__name__)

INVALID_TEMPLATE = "accounts/invite_invalid.html"


class InviteView(RegistrationGatedView, FormView[InviteSignupForm]):
    """Show the signup form for a usable invite and redeem it on submit.

    Works in every mode except ``disabled``. An unknown, expired, revoked or
    used-up token always gets the same 404 page. The token is in the URL, so
    every response says not to send a ``Referer`` and not to be cached.
    """

    form_class = InviteSignupForm
    template_name = "accounts/invite_signup.html"

    @override
    def is_allowed(self, mode: RegistrationMode) -> bool:
        """Invite links work in every mode except ``disabled``."""
        return invite_redemption_allowed(mode)

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Add the headers that keep the token out of ``Referer`` and caches.

        ``strict-origin`` sends no path, so the token never leaves the page. Not
        ``no-referrer``: that makes browsers send ``Origin: null`` on this page's
        own form POST, which Django's CSRF check rejects (found by the E13-04
        browser tests).
        """
        response = super().dispatch(request, *args, **kwargs)
        response["Referrer-Policy"] = "strict-origin"
        response["Cache-Control"] = "no-store"
        return response

    def invalid_response(self) -> HttpResponse:
        """Render the shared "this link doesn't work" page with a 404."""
        response = TemplateResponse(self.request, INVALID_TEMPLATE, status=404)
        return response.render()

    @override
    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Show the form, or the invalid page when the token cannot be used."""
        if request.user.is_authenticated:
            return redirect("accounts:profile")
        if find_usable_invite(kwargs["token"]) is None:
            return self.invalid_response()
        return super().get(request, *args, **kwargs)

    @override
    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Redeem the invite from the submitted form."""
        if request.user.is_authenticated:
            return redirect("accounts:profile")
        return super().post(request, *args, **kwargs)

    @override
    def form_valid(self, form: InviteSignupForm) -> HttpResponse:
        """Redeem the invite, sign the new user in and send them on."""
        data = form.cleaned_data
        try:
            user = redeem_invite(
                self.kwargs["token"],
                username=data["username"],
                email=data["email"],
                password=data["password1"],
                display_name=data["display_name"],
            )
        except InvalidInviteError:
            return self.invalid_response()
        except ValidationError as error:
            form.add_redemption_errors(error)
            return self.form_invalid(form)
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        logger.info("Account %s joined from an invite", user.pk)
        return redirect(self.get_success_url())

    @override
    def get_success_url(self) -> str:
        """Go where signing in goes."""
        return str(settings.LOGIN_REDIRECT_URL)
