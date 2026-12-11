"""Order teams by hand: create a hand-ordered ranking, or change one you own."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.forms.manual_ranking import ManualRankingForm
from rankings.models import Cohort, Mode, RankingConfig
from rankings.services.access import require_edit
from rankings.services.manual import (
    MAX_TEAMS,
    ManualRow,
    add_team,
    eligible_choices,
    move_team,
    parse_manual_rows,
    remove_team,
    row_errors,
    save_manual_ranking,
)

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/manual.html"


def _posted_rows(request: HttpRequest) -> list[ManualRow]:
    """Return the teams in the posted order, with their notes."""
    return parse_manual_rows(request.POST.getlist("team"), request.POST.getlist("note"))


def _posted_scope(request: HttpRequest, config: RankingConfig) -> RankingConfig:
    """Return an unsaved config holding the season and cohort typed so far.

    Adding, removing and moving a team redraws the page without validating the
    options, so the picker needs the typed season and cohort to offer the right
    teams. Anything unreadable falls back to the saved value.
    """
    post = request.POST
    cohort = post.get("cohort", "")

    def number(name: str, fallback: int | None) -> int | None:
        """Return the posted whole number, ``fallback`` if absent, None if blank."""
        if name not in post:
            return fallback
        text = str(post[name]).strip()
        return int(text) if text.isdigit() else None

    return RankingConfig(
        season_id=number("season", cast("int | None", config.season_id)),
        cohort=cohort if cohort in Cohort.values else config.cohort,
        conference_id=number("conference", cast("int | None", config.conference_id)),
    )


class ManualRankingView(LoginRequiredMixin, View):
    """Create a hand-ordered ranking (no slug) or edit one the member owns (slug).

    A POST does one thing, chosen by the button pressed: add, remove or move a
    team (all just draw the page again, so they work without JavaScript), or
    save. Saving shows the problems or redirects to the ranking's page. Only the
    owner may edit; staff and other members get 403.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank hand-ordered one."""
        if slug is None:
            return RankingConfig(mode=Mode.MANUAL)
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        if not config.is_manual or config.is_adjusted or config.is_consensus:
            # Formula rankings are edited in the builder; the mode never changes.
            raise Http404
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        form: ManualRankingForm,
        rows: list[ManualRow],
        errors: list[str] | None = None,
        scope: RankingConfig | None = None,
    ) -> HttpResponse:
        """Draw the page with the current order and a picker for ``scope``'s teams."""
        listed = {row.team.pk for row in rows}
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "rows": rows,
            "errors": errors or [],
            "choices": [
                c for c in eligible_choices(scope or config) if c.team_id not in listed
            ],
            "max_teams": MAX_TEAMS,
            "full": len(rows) >= MAX_TEAMS,
        }
        return render(request, TEMPLATE, context)

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank or an existing hand-ordered ranking."""
        config = self._config(slug, request)
        # A blank ranking has no primary key yet, so its related manager is unusable.
        entries = (
            [] if config._state.adding else config.manual_entries.select_related("team")
        )
        rows = [ManualRow(team=entry.team, note=entry.note) for entry in entries]
        return self._page(request, config, ManualRankingForm(instance=config), rows)

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Add, remove or move a team, or save the ranking."""
        config = self._config(slug, request)
        rows = _posted_rows(request)
        post = request.POST
        if post.get("action") == "add_team":
            return self._redraw(
                request, config, add_team(rows, post.get("pick_team", ""))
            )
        if removed := post.get("remove_team", ""):
            return self._redraw(request, config, remove_team(rows, removed))
        if moved := post.get("move_up", ""):
            return self._redraw(request, config, move_team(rows, moved, "up"))
        if moved := post.get("move_down", ""):
            return self._redraw(request, config, move_team(rows, moved, "down"))
        form = ManualRankingForm(request.POST, instance=config)
        # The cohort and season the member chose decide which teams are allowed.
        errors = row_errors(form.instance, rows) if form.is_valid() else []
        if not form.is_valid() or errors:
            return self._page(request, config, form, rows, errors)
        saved = save_manual_ranking(form.instance, cast(User, request.user), rows)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    def _redraw(
        self, request: HttpRequest, config: RankingConfig, rows: list[ManualRow]
    ) -> HttpResponse:
        """Draw the page again after a team was added, removed or moved."""
        names = ManualRankingForm.Meta.fields
        initial = {name: request.POST.get(name, "") for name in names}
        form = ManualRankingForm(initial=initial, instance=config)
        scope = _posted_scope(request, config)
        return self._page(request, config, form, rows, scope=scope)
