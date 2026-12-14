"""Admin for StatDefinition."""

from django.contrib import admin

from stats.models import StatDefinition


@admin.register(StatDefinition)
class StatDefinitionAdmin(admin.ModelAdmin[StatDefinition]):
    """Browse StatDefinition rows in the admin."""

    list_display = ("id", "key", "label", "short_label", "entity")
    list_filter = ("entity", "category", "unit")
    search_fields = ("key", "label")
