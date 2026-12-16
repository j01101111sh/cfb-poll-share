"""Build a multi-step ranking, or change one you own, with a live preview."""

import logging
from dataclasses import dataclass
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.forms.stage_ranking import StageRankingForm
from rankings.models import Mode, RankingConfig
from rankings.services.access import require_edit
from rankings.services.builder import Preview, picker_groups
from rankings.services.stage_builder import (
    KIND_LABELS,
    MAX_TERMS,
    StageRow,
    add_term,
    build_specs,
    build_stage_preview,
    new_stage,
    parse_stage_rows,
    remove_stage,
    remove_term,
    save_stage_ranking,
    saved_rows,
)
from rankings.services.stages import MAX_DEPTH, MAX_STAGES
from rankings.views.htmx_builder import count_words, render_builder

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/stages.html"
UPDATE_TEMPLATE = "rankings/stages_update.html"


@dataclass
class _Edit:
    """What an add or remove button did, for the focus and status after a swap."""

    status: str = ""
    focus_stage: int = -1
    focus_term: int = -1
    focus_heading: bool = False


class StageRankingView(LoginRequiredMixin, View):
    """Create a multi-step ranking (no slug) or edit one the member owns (slug).

    A POST does one thing, chosen by the button pressed: add or remove a stage
    or a term (each just draws the page again, so they work without
    JavaScript), or save. Saving shows the problems or redirects to the
    ranking's page. Only the owner may edit; staff and other members get 403.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank multi-step one."""
        if slug is None:
            return RankingConfig(mode=Mode.STAGED)
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        if not config.is_staged:
            # A ranking keeps the mode it was created in.
            raise Http404
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        form: StageRankingForm,
        rows: list[StageRow],
        errors: list[str] | None = None,
        edit: _Edit | None = None,
    ) -> HttpResponse:
        """Draw the page with the current stages and a preview of the graph.

        When htmx asked for part of the page (an add or remove), only the stages
        section, the preview and a screen-reader status are drawn. ``edit``
        says what was just done, so focus and the status line can follow it.
        """
        edit = edit or _Edit()
        preview: Preview | None = None
        if rows and (not form.is_bound or form.is_valid()):
            preview = build_stage_preview(form.instance, rows)
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "rows": rows,
            "names": [row.name or f"Stage {i + 1}" for i, row in enumerate(rows)],
            "errors": errors or [],
            "groups": picker_groups(),
            "kinds": KIND_LABELS,
            "max_stages": MAX_STAGES,
            "max_terms": MAX_TERMS,
            "max_depth": MAX_DEPTH,
            "full": len(rows) >= MAX_STAGES,
            "preview": preview,
            "post_url": request.path,
            "focus_stage": edit.focus_stage,
            "focus_term": edit.focus_term,
            "focus_heading": edit.focus_heading,
            "status": edit.status,
        }
        return render_builder(request, TEMPLATE, UPDATE_TEMPLATE, context)

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank or an existing multi-step ranking."""
        config = self._config(slug, request)
        rows = [] if config._state.adding else saved_rows(config)
        return self._page(request, config, StageRankingForm(instance=config), rows)

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Add or remove a stage or term, or save the ranking."""
        config = self._config(slug, request)
        rows = parse_stage_rows(request.POST)
        if (edit := self._edit_rows(request, rows)) is not None:
            names = StageRankingForm.Meta.fields
            initial = {name: request.POST.get(name, "") for name in names}
            form = StageRankingForm(initial=initial, instance=config)
            return self._page(request, config, form, rows, edit=edit)
        form = StageRankingForm(request.POST, instance=config)
        _specs, errors = build_specs(rows)
        if not form.is_valid() or errors:
            return self._page(request, config, form, rows, errors)
        saved = save_stage_ranking(form.instance, cast(User, request.user), rows)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    @staticmethod
    def _edit_rows(request: HttpRequest, rows: list[StageRow]) -> _Edit | None:
        """Apply an add or remove button to ``rows``.

        Returns what was done, or None when no such button was pressed.
        """
        post = request.POST
        if added := post.get("add_stage", ""):
            edit = _Edit()
            if len(rows) < MAX_STAGES and (row := new_stage(added, len(rows) + 1)):
                rows.append(row)
                edit = _Edit(
                    status=f"Added a {row.kind_label} stage. "
                    f"{count_words(len(rows), 'stage')}.",
                    focus_stage=len(rows) - 1,
                )
            return edit
        if (index := post.get("add_term", "")).isdigit():
            stage = int(index)
            before = len(rows[stage].terms) if stage < len(rows) else 0
            add_term(rows, stage)
            terms = len(rows[stage].terms) if stage < len(rows) else 0
            if terms > before:
                return _Edit(
                    status=f"Added a term to stage {stage + 1}. "
                    f"{count_words(terms, 'term')}.",
                    focus_stage=stage,
                    focus_term=terms - 1,
                )
            return _Edit()
        if (index := post.get("remove_stage", "")).isdigit():
            number = int(index) + 1
            remove_stage(rows, int(index))
            return _Edit(
                status=f"Removed stage {number}. {count_words(len(rows), 'stage')}.",
                focus_heading=True,
            )
        if (spot := post.get("remove_term", "")).count(":") == 1:
            stage_text, term_text = spot.split(":")
            if stage_text.isdigit() and term_text.isdigit():
                remove_term(rows, int(stage_text), int(term_text))
                return _Edit(
                    status=f"Removed term {int(term_text) + 1} of stage "
                    f"{int(stage_text) + 1}.",
                    focus_heading=True,
                )
            return _Edit()
        return None


class StagePreviewView(LoginRequiredMixin, View):
    """On POST, score the unsaved graph and draw the preview panel.

    Nothing is saved. Any signed-in member may preview: it reads only warehouse
    stats, and the graph is the member's own unsaved one.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest) -> HttpResponse:
        """Return the preview for the posted options and stages."""
        data = request.POST.copy()
        # The title does not affect scoring, so a blank one must not block a preview.
        data["title"] = data.get("title") or "Preview"
        form = StageRankingForm(data, instance=RankingConfig(mode=Mode.STAGED))
        if not form.is_valid():
            problem = next(iter(form.errors.values()))[0]
            preview = Preview(problem=str(problem))
        else:
            preview = build_stage_preview(form.instance, parse_stage_rows(data))
        return render(request, "rankings/builder_preview.html", {"preview": preview})
