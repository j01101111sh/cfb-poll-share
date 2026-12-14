"""Admin for HumanBracket."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import HumanBracket


@admin.register(HumanBracket)
class HumanBracketAdmin(ReadOnlyModelAdmin[HumanBracket]):
    """Browse HumanBracket rows in the admin."""

    list_display = ("id", "owner", "field", "slug", "name", "visibility", "created_at")
    list_filter = ("visibility",)
    search_fields = ("name",)
    list_select_related = ("owner", "field")
    raw_id_fields = ("owner", "field")
