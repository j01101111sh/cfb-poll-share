"""Admin for Season."""

from django.contrib import admin

from stats.models import Season


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin[Season]):
    """Browse Season rows in the admin."""

    list_display = ("year",)
