"""Ask for a password reset link by email."""

from typing import Any, override

from django.http import Http404, HttpRequest, HttpResponse
from django.urls import reverse_lazy
from django.views.generic import FormView

from accounts.forms.password_reset_request import PasswordResetRequestForm
from accounts.services.reset_email import email_reset_enabled, request_reset_email


class PasswordResetRequestView(FormView[PasswordResetRequestForm]):
    """Take an email address and send a link if an account uses it.

    Answers 404 while no email server is configured. The answer is the same
    whether or not an account matched.
    """

    template_name = "accounts/password_reset_request.html"
    form_class = PasswordResetRequestForm
    success_url = reverse_lazy("accounts:password-reset-sent")

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Hide the page when email is not set up."""
        if not email_reset_enabled():
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    @override
    def form_valid(self, form: PasswordResetRequestForm) -> HttpResponse:
        """Send the email, then show the same confirmation for everyone."""
        request_reset_email(self.request, form.cleaned_data["email"])
        return super().form_valid(form)
