"""One-time page that claims the first admin account."""

import logging
from typing import Any, override

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import FormView

from accounts.forms.setup import SetupForm
from accounts.services.client_ip import client_ip
from accounts.services.first_admin import (
    InvalidSetupTokenError,
    SetupClosedError,
    admin_exists,
    claim_first_admin,
)
from accounts.services.rate_limit import FailureLimit

logger = logging.getLogger(__name__)

WRONG_CODE_MESSAGE = (
    "That setup token is not right. Copy it from the web server's log output."
)
TOO_MANY_ATTEMPTS = "Too many failed attempts. Wait a few minutes and try again."


def _limit() -> FailureLimit:
    """Return the per-IP limit on wrong setup tokens, from the sign-in settings."""
    return FailureLimit(
        scope="setup-ip",
        max_failures=settings.LOGIN_MAX_FAILURES_PER_IP,
        window_seconds=settings.LOGIN_FAILURE_WINDOW_SECONDS,
    )


class SetupView(FormView[SetupForm]):
    """Create the first admin from the setup token. 404 once an admin exists."""

    template_name = "accounts/setup.html"
    form_class = SetupForm

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Hide the page once any admin exists."""
        if admin_exists():
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    @override
    def form_valid(self, form: SetupForm) -> HttpResponse:
        """Claim the admin account and sign the new admin in."""
        ip = client_ip(self.request)
        limit = _limit()
        if limit.is_blocked(ip):
            form.add_error(None, TOO_MANY_ATTEMPTS)
            return self.form_invalid(form)
        try:
            user = claim_first_admin(
                token=form.cleaned_data["token"],
                username=form.cleaned_data["username"],
                password=form.cleaned_data["password"],
            )
        except SetupClosedError:
            raise Http404 from None
        except InvalidSetupTokenError:
            limit.record(ip)
            logger.warning("Wrong setup token submitted: ip=%s", ip)
            form.add_error("token", WRONG_CODE_MESSAGE)
            return self.form_invalid(form)
        except ValidationError as error:
            form.add_error("password", error)
            return self.form_invalid(form)
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        # The new admin's first stop is the ops dashboard, not the home page.
        return redirect(reverse("core:ops-dashboard"))
