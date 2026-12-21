"""Admin for Favorite."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from core.models import Favorite


@admin.register(Favorite)
class FavoriteAdmin(ReadOnlyModelAdmin[Favorite]):
    """Browse Favorite rows in the admin."""

    allow_delete = True

    list_display = ("id", "user", "team", "created_at")
    list_select_related = ("user", "team")
    raw_id_fields = ("user", "team", "conference", "model")
