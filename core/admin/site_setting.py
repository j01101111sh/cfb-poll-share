"""Admin for runtime settings: shows where each value comes from."""

from typing import Any, override

from django import forms
from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.template.response import TemplateResponse

from config.runtime_settings import RUNTIME_SETTINGS
from core.models import SiteSetting
from core.services import runtime_settings

SECRET_MASK = "(set)"
EMPTY_SECRET = "(not set)"


class SiteSettingForm(forms.ModelForm):
    """Pick the setting from the ones the admin may still change."""

    class Meta:
        """Form options."""

        model = SiteSetting
        fields = ("key", "value")

    @override
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Limit new rows to settings that are neither secret nor set by env."""
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            return  # The key of an existing row is read-only (see the admin).
        choices = [
            (item.setting.key, item.setting.key)
            for item in runtime_settings.resolve_all()
            if not item.setting.secret and not item.read_only
        ]
        self.fields["key"] = forms.ChoiceField(choices=choices)


@admin.register(SiteSetting)
class SiteSettingAdmin(admin.ModelAdmin[SiteSetting]):
    """Saved runtime settings, plus a table of every effective value."""

    form = SiteSettingForm
    list_display = ("key", "value", "source", "updated_at")
    change_list_template = "admin/core/sitesetting/change_list.html"

    @admin.display(description="Source")
    def source(self, obj: SiteSetting) -> str:
        """Say where the effective value comes from; a saved row can be overridden."""
        return runtime_settings.resolve(obj.key).source.value

    @override
    def get_queryset(self, request: HttpRequest) -> QuerySet[SiteSetting]:
        """Return rows for known keys only, so the source column always resolves."""
        known = [setting.key for setting in RUNTIME_SETTINGS]
        return super().get_queryset(request).filter(key__in=known)

    @override
    def get_readonly_fields(
        self, request: HttpRequest, obj: SiteSetting | None = None
    ) -> tuple[str, ...]:
        """Lock the key of an existing row, and everything when env sets it."""
        if obj is None:
            return ()
        if runtime_settings.resolve(obj.key).read_only:
            return ("key", "value")
        return ("key",)

    @override
    def has_change_permission(
        self, request: HttpRequest, obj: SiteSetting | None = None
    ) -> bool:
        """Refuse changes to a setting the environment sets."""
        if obj is not None and runtime_settings.resolve(obj.key).read_only:
            return False
        return super().has_change_permission(request, obj)

    @override
    def changelist_view(
        self, request: HttpRequest, extra_context: dict[str, str] | None = None
    ) -> TemplateResponse:
        """Add the table of every runtime setting and its source."""
        rows = [
            {
                "key": item.setting.key,
                "value": _display_value(item),
                "source": item.source.value,
                "read_only": item.read_only,
                "description": item.setting.description,
            }
            for item in runtime_settings.resolve_all()
        ]
        context: dict[str, Any] = {**(extra_context or {}), "effective_settings": rows}
        return super().changelist_view(request, context)


def _display_value(item: runtime_settings.ResolvedSetting) -> str:
    """Return the value as text, never revealing a secret."""
    if item.setting.secret:
        return SECRET_MASK if item.value else EMPTY_SECRET
    return item.setting.serialize(item.value)
