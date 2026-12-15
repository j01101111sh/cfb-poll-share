"""Admin for Bracket."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import Bracket


@admin.register(Bracket)
class BracketAdmin(ReadOnlyModelAdmin[Bracket]):
    """Browse Bracket rows in the admin."""

    list_display = ("id", "owner", "model", "version", "slug", "name", "visibility")
    list_filter = ("visibility",)
    search_fields = ("name",)
    list_select_related = ("owner", "model")
    raw_id_fields = ("owner", "model", "field", "parent")
