"""Public signup page, available only when registration is open."""

import logging
from typing import override

from django.conf import settings
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views.generic import FormView

from accounts.forms.signup import SignupForm
from accounts.services.registration import RegistrationMode, public_signup_allowed
from accounts.views.registration_gate import RegistrationGatedView

logger = logging.getLogger(__name__)


class SignupView(RegistrationGatedView, FormView[SignupForm]):
    """Create an account and sign it in. Works in ``open`` mode only."""

    form_class = SignupForm
    template_name = "accounts/signup.html"
    success_url = settings.LOGIN_REDIRECT_URL

    @override
    def is_allowed(self, mode: RegistrationMode) -> bool:
        """Anyone may sign up only when the host opened registration."""
        return public_signup_allowed(mode)

    @override
    def get(self, request: HttpRequest, *args: str, **kwargs: str) -> HttpResponse:
        """Send people who are already signed in on their way."""
        if request.user.is_authenticated:
            return redirect(self.get_success_url())
        return super().get(request, *args, **kwargs)

    @override
    def form_valid(self, form: SignupForm) -> HttpResponse:
        """Save the account, sign it in and go to the success page."""
        user = form.save()
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        logger.info("Account %s signed up", user.pk)
        return redirect(self.get_success_url())
