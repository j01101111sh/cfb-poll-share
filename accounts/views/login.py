"""Sign-in page."""

from typing import Any, override

from django.contrib.auth.views import LoginView as DjangoLoginView

from accounts.forms.login import LoginForm
from accounts.models import User
from accounts.services.registration import public_signup_allowed
from accounts.services.reset_email import email_reset_enabled


class LoginView(DjangoLoginView[User]):
    """Ask for a username and password. Signed-in visitors are sent onward."""

    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add flags for the optional "forgot password" and "create account" links.

        The first shows only when email can be sent, the second only when
        registration is open.
        """
        context = super().get_context_data(**kwargs)
        context["email_reset_enabled"] = email_reset_enabled()
        context["signup_open"] = public_signup_allowed()
        return context
