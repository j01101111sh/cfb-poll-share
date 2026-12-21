"""Admin for Season."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import Season


@admin.register(Season)
class SeasonAdmin(ReadOnlyModelAdmin[Season]):
    """Browse Season rows in the admin."""

    allow_delete = True

    list_display = ("year",)
