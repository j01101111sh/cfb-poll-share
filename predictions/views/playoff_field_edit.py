"""Staff enter or change a playoff field by hand."""

import logging
from typing import Any

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from predictions.forms.bracket import PlayoffFieldForm
from predictions.models import PlayoffField
from predictions.services.bracket_access import require_field_edit
from predictions.services.bracket_formats import (
    BracketFormat,
    UnknownFormatError,
    get_format,
)
from predictions.services.playoff_field import save_field

logger = logging.getLogger(__name__)


class PlayoffFieldEditView(LoginRequiredMixin, View):
    """Show and save the seeds for ``?season=<year>&format=<slug>``. Staff only.

    The same URL answers GET (the form) and POST (save). Anyone who is not
    staff gets 403, and a missing or unknown season or format gets 404.
    """

    http_method_names = ["get", "post"]  # noqa: RUF012  # Django declares this as a plain list
    template_name = "predictions/playoff_field_edit.html"

    def _target(self, request: HttpRequest) -> tuple[int, BracketFormat]:
        """Return the season and format named in the query string, or 404."""
        require_field_edit(request.user)
        try:
            season = int(request.GET.get("season", ""))
            return season, get_format(request.GET.get("format", ""))
        except ValueError, UnknownFormatError:
            raise Http404 from None

    def _render(
        self,
        request: HttpRequest,
        season: int,
        fmt: BracketFormat,
        form: PlayoffFieldForm,
    ) -> HttpResponse:
        """Render the form."""
        context: dict[str, Any] = {"form": form, "season": season, "fmt": fmt}
        return render(request, self.template_name, context)

    def get(self, request: HttpRequest) -> HttpResponse:
        """Show the form, filled from the stored field when there is one."""
        season, fmt = self._target(request)
        existing = PlayoffField.objects.filter(
            season_id=season, format_slug=fmt.slug
        ).first()
        initial = PlayoffFieldForm.initial_for(existing) if existing else None
        return self._render(
            request, season, fmt, PlayoffFieldForm(fmt, season, initial=initial)
        )

    def post(self, request: HttpRequest) -> HttpResponse:
        """Save the field and open its page, or show what is wrong."""
        season, fmt = self._target(request)
        form = PlayoffFieldForm(fmt, season, request.POST)
        if form.is_valid():
            try:
                field = save_field(
                    request.user,
                    season,
                    fmt.slug,
                    form.seeds(),
                    form.cleaned_data["lock_at"],
                )
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(request, "Saved the playoff field.")
                return HttpResponseRedirect(
                    reverse(
                        "predictions:bracket-field", args=[season, field.format_slug]
                    )
                )
        return self._render(request, season, fmt, form)
