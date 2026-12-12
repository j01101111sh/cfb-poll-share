"""One bracket: the picks, the real results beside them, and how it is scoring."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from accounts.services.member_names import member_name
from predictions.forms.bracket import BracketSettingsForm
from predictions.models import Bracket, BracketPick
from predictions.services.bracket_access import can_edit_bracket, require_bracket_view
from predictions.services.bracket_formats import parse_format
from predictions.services.bracket_grading import grade_bracket
from predictions.services.bracket_page import field_standing
from predictions.services.bracket_real import field_seeds
from predictions.services.bracket_view import (
    picked_columns,
    real_columns,
    school_names,
)
from predictions.services.share_card import bracket_card


class BracketDetailView(LoginRequiredMixin, TemplateView):
    """Show a bracket by its slug to any signed-in member.

    The format and the field are the copies stored when it locked. The real
    bracket is read from the games synced so far. Only the owner sees the
    settings form.
    """

    template_name = "predictions/bracket_detail.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the picked and real brackets, the grade and the baselines."""
        context = super().get_context_data(**kwargs)
        bracket = get_object_or_404(
            Bracket.objects.select_related("owner", "model", "field__season", "parent"),
            slug=self.kwargs["slug"],
        )
        require_bracket_view(self.request.user, bracket)
        fmt = parse_format(bracket.format_snapshot, "bracket")
        picks = list(BracketPick.objects.filter(bracket=bracket))
        seeds = {int(seed): team for seed, team in bracket.seeds.items()}
        standing = field_standing(bracket.field, fmt, seeds)
        grade = grade_bracket(bracket, fmt, standing.real, picks)
        names = school_names(
            {
                team
                for pick in picks
                for team in (pick.home_team_season_id, pick.away_team_season_id)
            }
            | set(seeds.values())
            | set(field_seeds(bracket.field).values())
        )
        is_owner = can_edit_bracket(self.request.user, bracket)
        columns = picked_columns(bracket, fmt, picks, grade, names)
        context.update(
            bracket=bracket,
            share_card=bracket_card(bracket, fmt, columns, grade),
            fmt=fmt,
            owner_name=member_name(bracket.owner),
            is_owner=is_owner,
            grade=grade,
            chalk=standing.chalk,
            picked_columns=columns,
            real_columns=real_columns(
                fmt, standing.real, field_seeds(bracket.field), names
            ),
            field_changed=seeds != field_seeds(bracket.field),
            final=columns[-1].cards[0] if columns and columns[-1].cards else None,
            settings_form=BracketSettingsForm(
                initial={"name": bracket.name, "visibility": bracket.visibility}
            )
            if is_owner
            else None,
        )
        return context
