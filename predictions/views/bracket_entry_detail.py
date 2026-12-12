"""One hand-made bracket: its picks, the real results beside them and its score."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.generic import TemplateView

from accounts.services.member_names import member_name
from predictions.forms.bracket import BracketSettingsForm
from predictions.models import HumanBracket
from predictions.services.bracket_build import field_format
from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import grade_picks
from predictions.services.bracket_page import field_standing
from predictions.services.bracket_real import field_seeds
from predictions.services.bracket_view import real_columns, school_names
from predictions.services.human_bracket import (
    can_edit_entry,
    current_picks,
    picks_visible,
    require_entry_view,
)
from predictions.services.human_bracket_view import entry_columns, entry_layout


class BracketEntryDetailView(LoginRequiredMixin, TemplateView):
    """Show a hand-made bracket by its slug to any signed-in member.

    Other members' picks stay hidden until the field's first kickoff. Only the
    owner sees the settings form and the link to change the picks.
    """

    template_name = "predictions/bracket_entry_detail.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the picks (when visible), the real bracket and the grade."""
        context = super().get_context_data(**kwargs)
        entry = get_object_or_404(
            HumanBracket.objects.select_related("owner", "field__season"),
            slug=self.kwargs["slug"],
        )
        user = self.request.user
        require_entry_view(user, entry)
        now = timezone.now()
        field = entry.field
        fmt: BracketFormat = field_format(field)
        seeds = field_seeds(field)
        standing = field_standing(field, fmt)
        names = school_names(seeds.values())
        is_owner = can_edit_entry(user, entry)
        visible = picks_visible(user, entry, now)
        layout = entry_layout(fmt, seeds, current_picks(entry))
        grade = grade_picks(fmt, layout.picks, standing.real)
        columns = entry_columns(fmt, layout, seeds, grade, names) if visible else ()
        final = layout.slots[-1] if layout.slots else None
        context.update(
            entry=entry,
            fmt=fmt,
            field=field,
            owner_name=member_name(entry.owner),
            is_owner=is_owner,
            picks_visible=visible,
            is_open=now < field.lock_at,
            grade=grade,
            chalk=standing.chalk,
            picked_columns=columns,
            real_columns=real_columns(fmt, standing.real, seeds, names),
            picks_made=len(layout.picks),
            game_count=len(layout.slots),
            champion=names.get(final.picked, "")
            if final is not None and final.picked is not None
            else "",
            settings_form=BracketSettingsForm(
                initial={"name": entry.name, "visibility": entry.visibility}
            )
            if is_owner
            else None,
        )
        return context
