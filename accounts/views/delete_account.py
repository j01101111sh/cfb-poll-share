"""Delete your own account."""

from typing import Any, override

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.views.generic import FormView

from accounts.forms.delete_account import DeleteAccountForm
from accounts.models import User
from accounts.services.account_deletion import AccountDeletionError, delete_account


class DeleteAccountView(LoginRequiredMixin, FormView[DeleteAccountForm]):
    """Explain what deletion does, then delete after a password check."""

    form_class = DeleteAccountForm
    template_name = "accounts/delete_account.html"

    def _user(self) -> User:
        """Return the signed-in user."""
        assert isinstance(self.request.user, User)  # nosec B101  # LoginRequiredMixin ran
        return self.request.user

    @override
    def get_form_kwargs(self) -> dict[str, Any]:
        """Pass the user to the form so it can check the password."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self._user()
        return kwargs

    @override
    def form_valid(self, form: DeleteAccountForm) -> HttpResponse:
        """Delete the account, end the session and go to the sign-in page."""
        user = self._user()
        try:
            delete_account(user)
        except AccountDeletionError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        logout(self.request)
        messages.success(self.request, "Your account was deleted.")
        return HttpResponseRedirect(reverse("accounts:login"))
