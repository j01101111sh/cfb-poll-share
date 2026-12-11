"""Change your own password."""

from typing import override

from django.contrib import messages
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import PasswordChangeView as DjangoPasswordChangeView
from django.http import HttpResponse
from django.urls import reverse_lazy


class PasswordChangeView(DjangoPasswordChangeView):
    """Ask for the current password and a new one. Sign-in is required.

    Django keeps the current session valid after the change and ends the
    user's other sessions.
    """

    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:password-change")

    @override
    def form_valid(self, form: PasswordChangeForm) -> HttpResponse:  # ty: ignore[missing-type-argument]  # not subscriptable at runtime
        """Save the new password and confirm with a toast."""
        response = super().form_valid(form)
        messages.success(self.request, "Your password was changed.")
        return response
