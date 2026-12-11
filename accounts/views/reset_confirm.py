"""Choose a new password from a single-use reset link."""

from typing import Any, override

from django.contrib import messages
from django.contrib.auth.forms import SetPasswordForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.views.generic import FormView

from accounts.models import PasswordResetLink, User
from accounts.services.reset_links import find_usable_link, redeem_link


class ResetConfirmView(FormView[SetPasswordForm]):  # ty: ignore[missing-type-argument]  # not subscriptable at runtime
    """Show the new-password form for a usable link; spend the link on success.

    Opening the page does not use the link up, so mail scanners that fetch
    URLs cannot waste it. A bad, used or expired link gets the same page, so the
    three cannot be told apart.
    """

    template_name = "accounts/reset_confirm.html"
    form_class = SetPasswordForm

    link: PasswordResetLink

    @override
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Find the link, or show the invalid-link page with a 404 status."""
        link = find_usable_link(kwargs["token"])
        if link is None:
            return TemplateResponse(
                request, "accounts/reset_invalid.html", status=404
            ).render()
        self.link = link
        return super().dispatch(request, *args, **kwargs)

    @override
    def get_form_kwargs(self) -> dict[str, Any]:
        """Give the form the link's user."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.link.user
        return kwargs

    @override
    def form_valid(self, form: SetPasswordForm) -> HttpResponse:  # ty: ignore[missing-type-argument]  # not subscriptable at runtime
        """Set the password and spend the link in one locked step."""

        def apply(user: User) -> None:
            """Set the password on the locked row's user, touching nothing else."""
            user.set_password(form.cleaned_data["new_password1"])
            user.save(update_fields=["password"])

        if not redeem_link(self.kwargs["token"], apply):
            # Someone else used the link between the page load and this post.
            return TemplateResponse(
                self.request, "accounts/reset_invalid.html", status=404
            ).render()
        messages.success(self.request, "Your password was changed. Sign in with it.")
        return redirect("accounts:login")
