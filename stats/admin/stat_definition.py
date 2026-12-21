"""Admin for StatDefinition."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import StatDefinition


@admin.register(StatDefinition)
class StatDefinitionAdmin(ReadOnlyModelAdmin[StatDefinition]):
    """Browse StatDefinition rows in the admin."""

    allow_delete = True

    list_display = ("id", "key", "label", "short_label", "entity")
    list_filter = ("entity", "category", "unit")
    search_fields = ("key", "label")
