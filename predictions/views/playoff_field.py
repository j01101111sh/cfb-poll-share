"""A playoff field's page: seeds, the real bracket, everyone's brackets and a what-if."""

from typing import Any, cast, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.generic import TemplateView

from accounts.services.member_names import member_name
from predictions.forms.bracket import WhatIfForm
from predictions.models import HumanBracket, PlayoffField, PredictiveModel
from predictions.services.bracket_access import can_edit_field, listed_brackets
from predictions.services.bracket_build import field_format
from predictions.services.bracket_grading import grade_bracket
from predictions.services.bracket_page import field_standing
from predictions.services.bracket_real import field_seeds
from predictions.services.bracket_view import real_columns, school_names
from predictions.services.playoff_field import whatif_field
from rankings.models import RankingConfig
from rankings.services.access import can_view, listed_rankings, owned_rankings


class PlayoffFieldView(LoginRequiredMixin, TemplateView):
    """Show one field: seeds, real results, ranked brackets, baselines, a what-if.

    Any signed-in member may open it. Brackets are listed when public or
    their own. The what-if (``?ranking=<slug>``) only reads a ranking the
    viewer may open and stores nothing.
    """

    template_name = "predictions/playoff_field.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the seeds, the real bracket, the bracket table and the what-if."""
        context = super().get_context_data(**kwargs)
        field = get_object_or_404(
            PlayoffField.objects.select_related("season"),
            season_id=self.kwargs["season"],
            format_slug=self.kwargs["format_slug"],
        )
        user = self.request.user
        fmt = field_format(field)
        seeds = field_seeds(field)
        standing = field_standing(field, fmt)
        names = school_names(seeds.values())
        rows = []
        brackets = list(
            listed_brackets(user, field)
            .select_related("model", "owner")
            .prefetch_related("picks")
        )
        for bracket in brackets:
            grade = grade_bracket(
                bracket, fmt, standing.real, list(bracket.picks.all())
            )
            rows.append((bracket, member_name(bracket.owner), grade))
        # Best so far first; the best possible finish breaks ties.
        rows.sort(key=lambda row: (-row[2].earned, -row[2].best_case, row[0].pk))
        now = timezone.now()
        my_models = PredictiveModel.objects.filter(
            owner_id=getattr(user, "pk", None), retired_at__isnull=True
        )
        whatif = None
        whatif_error = ""
        form = WhatIfForm(
            (owned_rankings(user) | listed_rankings(user)).distinct(),
            self.request.GET or None,
        )
        if "ranking" in self.request.GET and form.is_valid():
            ranking = cast(RankingConfig, form.cleaned_data["ranking"])
            if can_view(user, ranking):
                try:
                    whatif = whatif_field(ranking, field)
                except ValidationError as error:
                    whatif_error = " ".join(error.messages)
        context.update(
            field=field,
            fmt=fmt,
            seed_rows=[
                (seed, names.get(team, "?"), seed in fmt.byes)
                for seed, team in sorted(seeds.items())
            ],
            real_columns=real_columns(fmt, standing.real, seeds, names),
            rows=rows,
            standing=standing,
            is_open=now < field.lock_at,
            can_edit_field=can_edit_field(user),
            my_models=my_models,
            my_entry=HumanBracket.objects.filter(
                owner_id=getattr(user, "pk", None), field=field
            ).first(),
            whatif=whatif,
            whatif_error=whatif_error,
            whatif_form=form,
            complete=len(seeds) == fmt.team_count,
        )
        return context
