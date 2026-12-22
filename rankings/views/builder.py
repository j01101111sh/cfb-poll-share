"""Build a ranking, or change one you own, with a live preview."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.views import View

from accounts.models import User
from core.views.htmx_partial import REQUEST_TYPE_HEADER, wants_partial
from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import RankingConfig
from rankings.services.access import require_edit
from rankings.services.builder import (
    DEFAULT_WEIGHT,
    MAX_WEIGHT,
    MIN_WEIGHT,
    ComponentRow,
    add_percents,
    build_preview,
    parse_rows,
    picker_groups,
    row_errors,
    save_ranking,
)
from rankings.services.builder_steps import (
    BASICS,
    BUILDER_STEPS,
    STATS,
    error_steps,
    first_step,
    recipe_summary,
    share_segments,
)
from rankings.services.prior_blend import curve_for
from rankings.services.ranking_templates import (
    UnknownTemplateError,
    get_template,
    load_templates,
)

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/builder.html"
UPDATE_TEMPLATE = "rankings/builder_update.html"


def _posted_rows(request: HttpRequest) -> list[ComponentRow]:
    """Return the stat rows in a posted builder form."""
    return parse_rows(request.POST.getlist("stat"), request.POST.getlist("weight"))


def _count(rows: list[ComponentRow]) -> str:
    """Return how many stats there are, worded for the status line."""
    return f"{len(rows)} stat" + ("" if len(rows) == 1 else "s")


def _initial_from_post(request: HttpRequest) -> dict[str, str]:
    """Return the posted options as initial values, without validating them."""
    names = RankingBuilderForm.Meta.fields
    return {name: request.POST.get(name, "") for name in names}


class RankingBuilderView(LoginRequiredMixin, View):
    """Create a ranking (no slug) or edit one the member owns (slug).

    A POST does one of three things, chosen by the button pressed: add a stat,
    remove a stat (both just draw the form again, so they work without
    JavaScript), or save. Saving shows the problems or redirects to the page.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank one when creating."""
        if slug is None:
            return RankingConfig()
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        form: RankingBuilderForm,
        rows: list[ComponentRow],
        errors: list[str] | None = None,
        *,
        focus: str = "",
        status: str = "",
        step: str = BASICS,
    ) -> HttpResponse:
        """Draw the builder with the preview of the current rows.

        When htmx asked for part of the page (an add or remove), only the stats
        section, the preview and a screen-reader status are drawn.
        ``focus`` is ``"picker"`` or ``"heading"``: which part of the stats step
        takes keyboard focus after the swap. ``step`` is the step shown first,
        unless a saved form has a problem in an earlier one.
        """
        add_percents(rows)
        preview = build_preview(config, rows) if rows else None
        if preview is not None:
            preview.prior_curve = curve_for(config)
        bad_steps = error_steps(form, errors or [])
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "rows": rows,
            "errors": errors or [],
            "groups": picker_groups([row.stat.key for row in rows]),
            "templates": load_templates() if config._state.adding else [],
            "min_weight": MIN_WEIGHT,
            "max_weight": MAX_WEIGHT,
            "preview": preview,
            "post_url": request.path,
            "focus": focus,
            "status": status,
            "steps": BUILDER_STEPS,
            "step": first_step(bad_steps, step),
            "bad_steps": bad_steps,
            # With no stats yet, the picker is the only useful tab.
            "tab": "add" if focus == "picker" or not rows else "yours",
            "segments": share_segments(rows),
            "summary": recipe_summary(form, rows),
        }
        partial = wants_partial(request)
        response = render(request, UPDATE_TEMPLATE if partial else TEMPLATE, context)
        # A cached fragment must never be served as the page on Back.
        patch_vary_headers(response, (REQUEST_TYPE_HEADER,))
        return response

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank, template-filled or existing ranking."""
        config = self._config(slug, request)
        if config.is_algebraic:
            # A formula ranking has its own editor.
            return HttpResponseRedirect(
                reverse("rankings:edit_formula", args=[config.slug])
            )
        if config.is_manual or config.is_points or config.is_staged:
            # A ranking keeps the mode it was created in; send it to its own editor.
            return HttpResponseRedirect(
                reverse(config.editor_route, args=[config.slug])
            )
        rows: list[ComponentRow] = []
        step = BASICS
        if not config._state.adding:
            rows = parse_rows(
                [c.stat.key for c in config.components.select_related("stat")],
                [str(c.weight.normalize()) for c in config.components.all()],
            )
        elif key := request.GET.get("template", ""):
            try:
                template = get_template(key)
            except UnknownTemplateError:
                raise Http404 from None
            config.title = template.title
            step = STATS
            rows = parse_rows(
                [c.stat_key for c in template.components],
                [f"{c.weight.normalize():f}" for c in template.components],
            )
        form = RankingBuilderForm(instance=config)
        return self._page(request, config, form, rows, step=step)

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Add or remove a stat, or save the ranking."""
        config = self._config(slug, request)
        if config.is_algebraic:
            # A formula ranking has its own editor.
            return HttpResponseRedirect(
                reverse("rankings:edit_formula", args=[config.slug])
            )
        if config.is_manual or config.is_points or config.is_staged:
            # A ranking keeps the mode it was created in; send it to its own editor.
            return HttpResponseRedirect(
                reverse(config.editor_route, args=[config.slug])
            )
        rows = _posted_rows(request)
        if added := request.POST.get("add_stat", ""):
            extra = parse_rows([added], [str(DEFAULT_WEIGHT)])
            rows += [
                row for row in extra if row.stat.key not in {r.stat.key for r in rows}
            ]
            label = next((r.stat.label for r in extra), added)
            status = f"Added {label}. {_count(rows)} in the ranking."
            return self._redraw(request, config, rows, focus="picker", status=status)
        if removed := request.POST.get("remove_stat", ""):
            label = next((r.stat.label for r in rows if r.stat.key == removed), removed)
            rows = [row for row in rows if row.stat.key != removed]
            status = f"Removed {label}. {_count(rows)} in the ranking."
            return self._redraw(request, config, rows, focus="heading", status=status)
        form = RankingBuilderForm(request.POST, instance=config)
        errors = row_errors(rows)
        if not form.is_valid() or errors:
            return self._page(request, config, form, rows, errors)
        saved = save_ranking(form.instance, cast(User, request.user), rows)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    def _redraw(
        self,
        request: HttpRequest,
        config: RankingConfig,
        rows: list[ComponentRow],
        *,
        focus: str,
        status: str,
    ) -> HttpResponse:
        """Draw the form again after an add or remove, keeping what was typed."""
        form = RankingBuilderForm(initial=_initial_from_post(request), instance=config)
        return self._page(
            request, config, form, rows, focus=focus, status=status, step=STATS
        )
