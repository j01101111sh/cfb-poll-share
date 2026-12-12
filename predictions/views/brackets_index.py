"""The brackets home page: every playoff field, and the viewer's own brackets."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from predictions.models import Bracket, HumanBracket, PlayoffField
from predictions.services.bracket_access import can_edit_field
from predictions.services.bracket_formats import shipped_formats
from rankings.services.access import Actor


class BracketsIndexView(LoginRequiredMixin, TemplateView):
    """List playoff fields (newest first) and the viewer's own brackets.

    Staff also see the form that sets up a field for a season and format.
    """

    template_name = "predictions/brackets_index.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the fields, the viewer's brackets and the formats staff may set up."""
        context = super().get_context_data(**kwargs)
        user: Actor = self.request.user
        names = {item.slug: item.name for item in shipped_formats()}
        context.update(
            fields=[
                (field, names.get(field.format_slug, field.format_slug))
                for field in PlayoffField.objects.all()
            ],
            my_brackets=Bracket.objects.filter(owner_id=getattr(user, "pk", None))
            .select_related("model", "field")
            .order_by("-locked_at"),
            my_entries=HumanBracket.objects.filter(owner_id=getattr(user, "pk", None))
            .select_related("field")
            .order_by("-created_at"),
            can_edit_field=can_edit_field(user),
            formats=shipped_formats(),
        )
        return context
