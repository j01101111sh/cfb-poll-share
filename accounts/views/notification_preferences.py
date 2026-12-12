"""Choose which kinds of notification to receive."""

from typing import Any, cast, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.views.generic import FormView

from accounts.forms.notification_preferences import NotificationPreferencesForm
from accounts.models import User
from accounts.services.notification_preferences import save_choices


class NotificationPreferencesView(
    LoginRequiredMixin, FormView[NotificationPreferencesForm]
):
    """Show and save the member's own notification preferences."""

    form_class = NotificationPreferencesForm
    template_name = "accounts/notification_preferences.html"

    @override
    def get_form_kwargs(self) -> dict[str, Any]:
        """Build the form for the signed-in member."""
        base = super().get_form_kwargs()
        return {"user": cast(User, self.request.user), "data": base.get("data")}

    @override
    def form_valid(self, form: NotificationPreferencesForm) -> HttpResponse:
        """Save the choices and return to the inbox."""
        request: HttpRequest = self.request
        save_choices(cast(User, request.user), set(form.cleaned_data["kinds"]))
        messages.success(request, "Your notification settings were saved.")
        return HttpResponseRedirect(reverse("accounts:notifications"))
