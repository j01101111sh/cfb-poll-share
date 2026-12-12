"""Fill in your own bracket for a playoff field, one round at a time."""

import logging
from typing import Any, cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from accounts.models import User
from predictions.forms.bracket import BracketSettingsForm
from predictions.models import HumanBracket, PlayoffField
from predictions.services.bracket_build import field_format
from predictions.services.bracket_real import field_seeds
from predictions.services.bracket_view import school_names
from predictions.services.human_bracket import (
    current_picks,
    default_entry_name,
    save_entry,
)
from predictions.services.human_bracket_view import entry_layout
from rankings.models import Visibility

logger = logging.getLogger(__name__)


class BracketEntryEditView(LoginRequiredMixin, View):
    """GET shows your bracket with a choice for every game whose teams are known.

    POST saves the choices, and the next round opens once the games before it
    have a pick. It works only before the field's first kickoff. Anyone signed in
    has their own entry; nobody can reach another member's.
    """

    http_method_names = ["get", "post"]  # noqa: RUF012  # Django declares this as a plain list
    template_name = "predictions/bracket_entry_edit.html"

    def _field(self, season: int, format_slug: str) -> PlayoffField:
        """Return the field or raise 404."""
        return get_object_or_404(
            PlayoffField.objects.select_related("season"),
            season_id=season,
            format_slug=format_slug,
        )

    def _render(
        self,
        request: HttpRequest,
        field: PlayoffField,
        picks: dict[str, int],
        form: BracketSettingsForm,
        problem: str = "",
    ) -> HttpResponse:
        """Render the bracket with the choices that are open."""
        fmt = field_format(field)
        seeds = field_seeds(field)
        layout = entry_layout(fmt, seeds, picks)
        seed_of = {team: seed for seed, team in seeds.items()}
        names = school_names(seeds.values())
        by_slot = {item.slot: item for item in layout.slots}
        rounds = []
        for rnd in fmt.rounds:
            games = []
            for slot in fmt.ordered_slots():
                if slot.round != rnd.number:
                    continue
                item = by_slot[slot.id]
                options = [
                    (team, seed_of[team], names.get(team, "?"))
                    for team in (item.home, item.away)
                    if team is not None and item.away is not None
                ]
                games.append((slot.id, options, item.picked))
            rounds.append((rnd, games))
        context: dict[str, Any] = {
            "field": field,
            "fmt": fmt,
            "rounds": rounds,
            "form": form,
            "picks_made": len(layout.picks),
            "game_count": len(layout.slots),
            "problem": problem,
            "complete": len(seeds) == fmt.team_count,
            "is_open": timezone.now() < field.lock_at,
            "entry": HumanBracket.objects.filter(
                owner=request.user, field=field
            ).first(),
        }
        return render(request, self.template_name, context)

    def get(self, request: HttpRequest, season: int, format_slug: str) -> HttpResponse:
        """Show your picks so far and the games you can still pick."""
        field = self._field(season, format_slug)
        user = cast(User, request.user)
        entry = HumanBracket.objects.filter(owner=user, field=field).first()
        picks = current_picks(entry) if entry is not None else {}
        form = BracketSettingsForm(
            initial={
                "name": entry.name if entry else default_entry_name(user, field),
                "visibility": entry.visibility if entry else Visibility.LINK_ONLY,
            }
        )
        return self._render(request, field, picks, form)

    def post(self, request: HttpRequest, season: int, format_slug: str) -> HttpResponse:
        """Save the choices, then show the bracket again with the next games open."""
        field = self._field(season, format_slug)
        user = cast(User, request.user)
        form = BracketSettingsForm(request.POST)
        posted: dict[str, int] = {}
        for key in request.POST:
            value = request.POST.get(key, "")
            if key.startswith("pick-") and value.isdigit():
                posted[key.removeprefix("pick-")] = int(value)
        if form.is_valid():
            try:
                saved = save_entry(
                    user,
                    field,
                    posted,
                    name=form.cleaned_data["name"],
                    visibility=form.cleaned_data["visibility"],
                )
            except ValidationError as error:
                return self._render(
                    request, field, posted, form, problem=" ".join(error.messages)
                )
            cleared = len(saved.layout.dropped)
            total = len(saved.layout.slots)
            note = f"Saved: {saved.made} of {total} games picked."
            if cleared:
                note += f" {cleared} pick(s) were cleared because the teams that feed them changed."
            messages.success(request, note)
            return HttpResponseRedirect(
                reverse("predictions:bracket-enter", args=[season, format_slug])
            )
        return self._render(request, field, posted, form)
