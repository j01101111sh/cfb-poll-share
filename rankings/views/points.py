"""Build a game-points ranking, or change one you own, with a live preview."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.forms.points_ranking import PointsRankingForm
from rankings.models import (
    Mode,
    OpponentLevel,
    RankingConfig,
    ResultCondition,
    RuleKind,
    Venue,
)
from rankings.services.access import require_edit
from rankings.services.builder import Preview
from rankings.services.points_scheme import (
    MAX_RULES,
    RuleRow,
    build_points_preview,
    game_stats,
    named_conferences,
    new_row,
    parse_rule_rows,
    row_errors,
    save_points_ranking,
)
from rankings.services.rule_conditions import RuleConditions
from rankings.services.rule_inputs import MAX_TIERS, condition_inputs
from rankings.views.htmx_builder import count_words, render_builder
from stats.models import PollType

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/points.html"
UPDATE_TEMPLATE = "rankings/points_update.html"


def _saved_rows(config: RankingConfig) -> list[RuleRow]:
    """Return a saved ranking's rules as editable rows."""
    return [
        RuleRow(
            kind=rule.kind,
            stat=rule.stat,
            comparison=rule.comparison,
            raw_threshold="" if rule.threshold is None else f"{rule.threshold:g}",
            raw_min="" if rule.margin_min is None else f"{rule.margin_min:g}",
            raw_max="" if rule.margin_max is None else f"{rule.margin_max:g}",
            raw_points=f"{rule.points.normalize():f}",
            threshold=rule.threshold,
            margin_min=rule.margin_min,
            margin_max=rule.margin_max,
            points=rule.points,
            tier=rule.tier,
            conditions=(conditions := RuleConditions.from_rule(rule)),
            boxes=condition_inputs(rule.tier, conditions),
        )
        for rule in config.points_rules.select_related("stat", "opponent_conference")
    ]


class PointsRankingView(LoginRequiredMixin, View):
    """Create a game-points ranking (no slug) or edit one the member owns (slug).

    A POST does one thing, chosen by the button pressed: add a rule or remove a
    rule (both just draw the page again, so they work without JavaScript; htmx
    swaps in only the rules section and the preview), or save. Saving shows the problems or redirects to the ranking's page. Only the
    owner may edit; staff and other members get 403.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank game-points one."""
        if slug is None:
            return RankingConfig(mode=Mode.POINTS)
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        if not config.is_points:
            # A ranking keeps the mode it was created in.
            raise Http404
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        form: PointsRankingForm,
        rows: list[RuleRow],
        errors: list[str] | None = None,
        *,
        focus_row: int = -1,
        focus_heading: bool = False,
        status: str = "",
    ) -> HttpResponse:
        """Draw the page with the current rules and a preview of the scheme.

        When htmx asked for part of the page (an add or remove), only the rules
        section, the preview and a screen-reader status are drawn. After the
        swap, focus goes to the points field of rule ``focus_row``, or to the
        section heading when ``focus_heading`` is set.
        """
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "rows": rows,
            "errors": errors or [],
            "stats": game_stats(),
            "kinds": RuleKind.choices,
            "condition_choices": {
                "tiers": [str(n) for n in range(1, MAX_TIERS + 1)],
                "conferences": [
                    (f"c:{pk}", name) for pk, name in named_conferences().items()
                ],
                "results": ResultCondition.choices,
                "levels": OpponentLevel.choices,
                "polls": PollType.choices,
                "venues": Venue.choices,
            },
            "max_rules": MAX_RULES,
            "full": len(rows) >= MAX_RULES,
            "preview": build_points_preview(self._scope(form, config), rows)
            if rows
            else None,
            "post_url": request.path,
            "focus_row": focus_row,
            "focus_heading": focus_heading,
            "status": status,
        }
        return render_builder(request, TEMPLATE, UPDATE_TEMPLATE, context)

    def _scope(self, form: PointsRankingForm, config: RankingConfig) -> RankingConfig:
        """Return an unsaved config holding the options currently in the form."""
        if form.is_bound and form.is_valid():
            return form.instance
        return config

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank or an existing game-points ranking."""
        config = self._config(slug, request)
        rows = [] if config._state.adding else _saved_rows(config)
        return self._page(request, config, PointsRankingForm(instance=config), rows)

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Add or remove a rule, or save the ranking."""
        config = self._config(slug, request)
        rows = parse_rule_rows(request.POST)
        if added := request.POST.get("add_rule", ""):
            if (row := new_row(added)) is not None and len(rows) < MAX_RULES:
                # A fresh row has not been typed into, so show no error yet.
                row.error = ""
                rows.append(row)
                status = f"Added {row.kind_label}. {count_words(len(rows), 'rule')}."
                return self._redraw(
                    request, config, rows, status=status, focus_row=len(rows) - 1
                )
            return self._redraw(request, config, rows)
        if removed := request.POST.get("remove_rule", ""):
            status = ""
            if removed.isdigit() and int(removed) < len(rows):
                gone = rows.pop(int(removed))
                status = f"Removed {gone.kind_label}. {count_words(len(rows), 'rule')}."
            return self._redraw(
                request, config, rows, status=status, focus_heading=True
            )
        form = PointsRankingForm(request.POST, instance=config)
        errors = row_errors(rows)
        if not form.is_valid() or errors:
            return self._page(request, config, form, rows, errors)
        saved = save_points_ranking(form.instance, cast(User, request.user), rows)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    def _redraw(
        self,
        request: HttpRequest,
        config: RankingConfig,
        rows: list[RuleRow],
        *,
        status: str = "",
        focus_row: int = -1,
        focus_heading: bool = False,
    ) -> HttpResponse:
        """Draw the form again after an add or remove, keeping what was typed."""
        names = PointsRankingForm.Meta.fields
        initial = {name: request.POST.get(name, "") for name in names}
        form = PointsRankingForm(initial=initial, instance=config)
        return self._page(
            request,
            config,
            form,
            rows,
            focus_row=focus_row,
            focus_heading=focus_heading,
            status=status,
        )


class PointsPreviewView(LoginRequiredMixin, View):
    """On POST, score the unsaved scheme and draw the preview panel.

    Nothing is saved. Any signed-in member may preview: it reads only warehouse
    stats, and the scheme is the member's own unsaved one.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Return the preview for the posted options and rules."""
        data = request.POST.copy()
        # The title does not affect scoring, so a blank one must not block a preview.
        data["title"] = data.get("title") or "Preview"
        form = PointsRankingForm(data, instance=RankingConfig(mode=Mode.POINTS))
        if not form.is_valid():
            problem = next(iter(form.errors.values()))[0]
            preview = Preview(problem=str(problem))
        else:
            preview = build_points_preview(form.instance, parse_rule_rows(data))
        return render(request, "rankings/builder_preview.html", {"preview": preview})
