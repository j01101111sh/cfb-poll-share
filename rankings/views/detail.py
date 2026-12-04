"""A ranking's page: its recipe, who made it, and the Fork button."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from accounts.services.member_names import member_name
from rankings.models import RankingConfig
from rankings.services.access import can_edit, require_view
from rankings.services.gallery import fork_credit


class RankingDetailView(LoginRequiredMixin, TemplateView):
    """Show one ranking's recipe by its permalink.

    Access follows ``rankings.services.access``: a ranking the viewer may not
    open answers 403. Scoring results arrive with a later issue.
    """

    template_name = "rankings/detail.html"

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
        context.update(
            config=config,
            components=config.components.select_related("stat"),
            owner_name=member_name(config.owner),
            credit=fork_credit(self.request.user, config),
            fork_count=config.forks.count(),
            is_owner=can_edit(self.request.user, config),
        )
        return context
