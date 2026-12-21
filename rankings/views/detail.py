"""A ranking's page: its recipe, who made it, and the Fork button."""

from typing import Any, override
from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.urls import reverse

from accounts.services.member_names import member_name
from core.services.export_links import ExportLink, export_links
from core.views.htmx_partial import HtmxTemplateView
from predictions.forms.backtest import BacktestForm
from predictions.services.ranking_models import models_from_ranking
from rankings.models import RankingConfig
from rankings.services.access import can_edit, require_view
from rankings.services.consensus import describe
from rankings.services.detail_tabs import parse_tab, tab_choices
from rankings.services.gallery import fork_credit
from rankings.services.game_points import config_rules
from rankings.services.permalinks import permalink_url
from rankings.services.ranking_results import (
    RankingResults,
    build_results,
    poll_choices,
)
from rankings.services.recipe_io import has_recipe
from rankings.services.results_table import build_results_table
from rankings.services.share_card import TOP_CHOICES, parse_top, ranking_card
from rankings.views.stability import supports_sensitivity


class RankingDetailView(LoginRequiredMixin, HtmxTemplateView):
    """Show one ranking's recipe by its permalink.

    Access follows ``rankings.services.access``: a ranking the viewer may not
    open answers 403. The results section compares the ranking with the polls;
    htmx swaps just that section when the week changes.
    """

    template_name = "rankings/detail.html"
    partial_name = "results"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the ranking, its components, owner and fork credit."""
        context = super().get_context_data(**kwargs)
        try:
            config = RankingConfig.objects.select_related(
                "owner", "season", "conference", "forked_from", "forked_from__owner"
            ).get(slug=self.kwargs["slug"])
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_view(self.request.user, config)
        source_models = models_from_ranking(self.request.user, config)
        tab = parse_tab(self.request.GET.get("tab"), has_models=bool(source_models))
        results = build_results(
            config, self.request.GET.get("week", ""), self.request.GET.get("poll", "")
        )
        context.update(
            config=config,
            consensus_sources=(
                config.consensus_sources.select_related("source")
                if config.is_consensus
                else []
            ),
            consensus_summary=describe(config) if config.is_consensus else "",
            components=config.components.select_related("stat"),
            rules=config_rules(config) if config.is_points else [],
            stage_list=(
                list(
                    config.stages.prefetch_related("terms__stat", "terms__input_stage")
                )
                if config.is_staged
                else []
            ),
            owner_name=member_name(config.owner),
            credit=fork_credit(self.request.user, config),
            fork_count=config.forks.count(),
            is_owner=can_edit(self.request.user, config),
            backtest_form=BacktestForm(initial={"season": config.season_id})
            if can_edit(self.request.user, config) and not config.is_manual
            else None,
            results=results,
            source_models=source_models,
            tab=tab.value,
            tabs=self._tab_links(has_models=bool(source_models)),
            can_show_stability=supports_sensitivity(config),
            poll_choices=poll_choices(),
            permalink=permalink_url(config, results),
            table=build_results_table(results),
            export_links=self._export_links(config),
            has_recipe=has_recipe(config),
            **self._share(config, results),
        )
        return context

    def _tab_links(self, *, has_models: bool) -> list[tuple[str, str, str]]:
        """Return ``(value, label, href)`` per tab, keeping the week and poll."""
        kept = {k: v for k in ("week", "poll") if (v := self.request.GET.get(k, ""))}
        return [
            (value, label, f"?{urlencode({'tab': value, **kept})}")
            for value, label in tab_choices(has_models=has_models)
        ]

    def _share(self, config: RankingConfig, results: RankingResults) -> dict[str, Any]:
        """Return the picture's alt text, URL and the top 10 / top 25 choices."""
        top = parse_top(self.request.GET.get("top", ""))
        kept = {k: v for k in ("week", "poll") if (v := self.request.GET.get(k, ""))}
        image = reverse("rankings:image", args=[config.slug])

        def link(size: int) -> str:
            """Return the image URL for a card of ``size`` teams."""
            return f"{image}?{urlencode({**kept, 'top': size})}"

        return {
            "share_src": link(top),
            "share_alt": ranking_card(config, results, top).alt_text,
            "share_sizes": [
                (f"Top {size}", f"?{urlencode({**kept, 'top': size})}", size == top)
                for size in TOP_CHOICES
            ],
        }

    def _export_links(self, config: RankingConfig) -> tuple[ExportLink, ...]:
        """Return the CSV, Excel, JSON and Reddit post links for this view."""
        slug = config.slug
        files = export_links(
            "rankings:export", self.request.GET, slug, formats=("csv", "xlsx", "json")
        )
        kept = urlencode(
            {k: v for k in ("week", "poll") if (v := self.request.GET.get(k, ""))}
        )
        reddit = reverse("rankings:reddit", args=[slug])
        return (
            *files,
            ExportLink(
                label="Reddit post", href=f"{reddit}?{kept}" if kept else reddit
            ),
        )
