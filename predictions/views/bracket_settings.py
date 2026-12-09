"""Rename a bracket or change who can see it."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.forms.bracket import BracketSettingsForm
from predictions.models import Bracket
from predictions.services.bracket_access import require_bracket_edit
from predictions.services.bracket_settings import update_bracket


class BracketSettingsView(LoginRequiredMixin, View):
    """On POST, save the name and visibility. Only the owner may (403 otherwise)."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Save the settings and go back to the bracket."""
        bracket = get_object_or_404(Bracket, slug=slug)
        require_bracket_edit(request.user, bracket)
        form = BracketSettingsForm(request.POST)
        if form.is_valid():
            try:
                update_bracket(
                    request.user,
                    bracket,
                    name=form.cleaned_data["name"],
                    visibility=form.cleaned_data["visibility"],
                )
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
            else:
                messages.success(request, "Saved.")
        else:
            messages.error(
                request, " ".join(str(m) for e in form.errors.values() for m in e)
            )
        return HttpResponseRedirect(reverse("predictions:bracket", args=[bracket.slug]))
