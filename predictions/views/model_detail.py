"""A predictive model's page: lock status, versions and a not-locked preview."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from accounts.services.member_names import member_name
from core.services.favorites import FavoriteKind, is_favorite
from predictions.forms.fork import ForkForm
from predictions.forms.simulation import SimulationForm
from predictions.models import ModelAuditEvent, Pick, PredictiveModel
from predictions.services.access import can_edit_model, require_model_view
from predictions.services.accuracy_trend import build_accuracy_trend
from predictions.services.audit import all_picks_locked_before_kickoff
from predictions.services.comments import can_comment, can_moderate, visible_comments
from predictions.services.lineage import next_version_number, versions_of
from predictions.services.model_tabs import parse_tab, tab_links
from predictions.services.preview import preview_picks
from predictions.services.scorecard import build_scorecard
from predictions.services.share_card import scorecard_card
from predictions.services.spread_calibration import build_spread_calibration
from predictions.services.summary_tiles import build_summary_tiles
from predictions.services.upcoming_picks import upcoming_picks
from rankings.services.access import can_view


class ModelDetailView(LoginRequiredMixin, TemplateView):
    """Show one model's scorecard by its slug (``<base>-v<n>``).

    The page is split into tabs chosen with ``?tab=``. Every tab gets the same
    context, and the template renders only the chosen one.

    Any signed-in member may open it by link. Only the owner sees the fork
    button. A model that has not locked yet shows a preview of next week's games;
    it is labelled as not locked and nothing in it is stored.
    """

    template_name = "predictions/model_detail.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the model, its lineage, its parameters and the preview."""
        context = super().get_context_data(**kwargs)
        try:
            model = PredictiveModel.objects.select_related(
                "owner", "source_ranking", "parent"
            ).get(slug=self.kwargs["slug"])
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_view(self.request.user, model)
        is_owner = can_edit_model(self.request.user, model)
        source = model.source_ranking
        # A locked model's picks are its own; a live recompute would only confuse.
        preview = (
            preview_picks(model)
            if not model.is_locked and model.retired_at is None
            else None
        )
        card = build_scorecard(model, self.request.GET.get("season", ""))
        context.update(
            card=card,
            tab=parse_tab(self.request.GET.get("tab")).value,
            tabs=tab_links(card.season),
            summary=build_summary_tiles(card) if card.graded else None,
            trend=build_accuracy_trend(model, card.season) if card.graded else None,
            spread=build_spread_calibration(model, card.season)
            if card.graded
            else None,
            # A locked model shows its locked and upcoming picks; an unlocked one
            # shows the preview below instead, so the forecast is built once.
            upcoming=upcoming_picks(model) if model.is_locked else None,
            share_card=scorecard_card(model, card) if card.graded else None,
            model=model,
            model_pinned=is_favorite(self.request.user, FavoriteKind.MODEL, model.pk),
            owner_name=member_name(model.owner),
            is_owner=is_owner,
            versions=versions_of(model),
            next_version=next_version_number(model),
            fork_form=ForkForm(initial={"hfa_points": model.hfa_points})
            if is_owner and model.is_locked
            else None,
            simulate_form=SimulationForm(
                initial={"season": source.season_id if source else None}
            )
            if is_owner
            else None,
            source=source
            if source is not None and can_view(self.request.user, source)
            else None,
            components=model.config_snapshot.get("components", []),
            rules=model.config_snapshot.get("rules", []),
            stages=model.config_snapshot.get("stages", []),
            formula=model.config_snapshot.get("formula", ""),
            pick_count=Pick.objects.filter(model=model, voided_at__isnull=True).count(),
            preview=preview,
            comment_threads=visible_comments(self.request.user, model),
            can_comment=can_comment(self.request.user, model),
            can_moderate=can_moderate(self.request.user, model),
            locked_before_kickoff=all_picks_locked_before_kickoff(model),
            audit_events=ModelAuditEvent.objects.filter(model=model).select_related(
                "game"
            ),
        )
        return context
