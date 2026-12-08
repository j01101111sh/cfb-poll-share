"""Combine rankings: create a consensus ranking, or change or recompute one you own."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.forms.consensus_ranking import ConsensusRankingForm
from rankings.models import CombineMethod, RankingConfig
from rankings.services.access import require_edit
from rankings.services.consensus import (
    MAX_SOURCES,
    SourceRow,
    parse_source_rows,
    recompute,
    save_consensus,
    source_choices,
    stored_source_rows,
)

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/consensus.html"


def _posted_rows(request: HttpRequest) -> list[SourceRow]:
    """Return the posted sources with their weights."""
    return parse_source_rows(
        request.POST.getlist("source"), request.POST.getlist("weight")
    )


class ConsensusRankingView(LoginRequiredMixin, View):
    """Create a consensus ranking (no slug) or edit one the member owns (slug).

    A POST does one thing, chosen by the button pressed: add or remove a source
    (the page is drawn again, so this works without JavaScript), recompute, or
    save. Only the owner may edit; staff and other members get 403.
    """

    def _config(self, slug: str | None, request: HttpRequest) -> RankingConfig:
        """Return the ranking being edited, or a blank consensus ranking."""
        if slug is None:
            return RankingConfig(combine_method=CombineMethod.AVERAGE_RANK)
        try:
            config = RankingConfig.objects.get(slug=slug)
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_edit(request.user, config)
        if not config.is_consensus:
            raise Http404
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        form: ConsensusRankingForm,
        rows: list[SourceRow],
        errors: list[str] | None = None,
    ) -> HttpResponse:
        """Draw the page with the current sources and a picker for more."""
        listed = {row.token for row in rows}
        context: dict[str, Any] = {
            "config": config,
            "form": form,
            "rows": rows,
            "errors": errors or [],
            "choices": [
                c
                for c in source_choices(cast(User, request.user), config)
                if c.token not in listed
            ],
            "max_sources": MAX_SOURCES,
            "full": len(rows) >= MAX_SOURCES,
        }
        return render(request, TEMPLATE, context)

    def get(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Show a blank or an existing consensus ranking."""
        config = self._config(slug, request)
        rows = [] if config._state.adding else stored_source_rows(config)
        return self._page(request, config, ConsensusRankingForm(instance=config), rows)

    def post(self, request: HttpRequest, slug: str | None = None) -> HttpResponse:
        """Add or remove a source, recompute, or save the ranking."""
        config = self._config(slug, request)
        user = cast(User, request.user)
        rows = _posted_rows(request)
        post = request.POST
        if post.get("action") == "add_source":
            rows += [
                row
                for row in parse_source_rows([post.get("pick_source", "")], ["1"])
                if row.token not in {r.token for r in rows}
            ][: max(0, MAX_SOURCES - len(rows))]
            return self._redraw(request, config, rows)
        if removed := post.get("remove_source", ""):
            rows = [row for row in rows if row.token != removed]
            return self._redraw(request, config, rows)
        if post.get("action") == "recompute" and not config._state.adding:
            return self._recompute(request, config, user)
        form = ConsensusRankingForm(post, instance=config)
        if not form.is_valid():
            return self._page(request, config, form, rows)
        try:
            saved = save_consensus(user, form.instance, rows)
        except ValidationError as error:
            return self._page(request, config, form, rows, error.messages)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    def _recompute(
        self, request: HttpRequest, config: RankingConfig, user: User
    ) -> HttpResponse:
        """Merge the saved sources again and open the ranking."""
        try:
            saved = recompute(user, config)
        except ValidationError as error:
            form = ConsensusRankingForm(instance=config)
            return self._page(
                request, config, form, stored_source_rows(config), error.messages
            )
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))

    def _redraw(
        self, request: HttpRequest, config: RankingConfig, rows: list[SourceRow]
    ) -> HttpResponse:
        """Draw the page again after a source was added or removed."""
        names = ConsensusRankingForm.Meta.fields
        initial = {name: request.POST.get(name, "") for name in names}
        form = ConsensusRankingForm(initial=initial, instance=config)
        return self._page(request, config, form, rows)
