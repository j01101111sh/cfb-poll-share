"""Edit your own display name and time zone."""

from typing import override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.forms.models import BaseModelForm
from django.http import HttpResponse
from django.urls import reverse_lazy
from django.views.generic import UpdateView

from accounts.forms.profile import ProfileForm
from accounts.models import User


class ProfileView(LoginRequiredMixin, UpdateView):
    """Show and save the signed-in member's own profile, never anyone else's."""

    form_class = ProfileForm
    template_name = "accounts/profile.html"
    success_url = reverse_lazy("accounts:profile")

    @override
    def get_object(self, queryset: object = None) -> User:
        """Return the signed-in user, so no id in the URL can pick another."""
        user = self.request.user
        assert isinstance(user, User)  # nosec B101  # LoginRequiredMixin ran
        return user

    @override
    def form_valid(self, form: BaseModelForm[User]) -> HttpResponse:
        """Save the profile and confirm with a toast."""
        messages.success(self.request, "Your profile was saved.")
        return super().form_valid(form)
