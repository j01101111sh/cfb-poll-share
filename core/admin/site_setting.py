"""Admin for runtime settings: shows where each value comes from."""

from typing import Any, cast, override
from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse

from config.runtime_settings import RUNTIME_SETTINGS
from core.admin.writable import WritableModelAdmin
from core.forms.cfbd_key import CfbdKeyForm
from core.models import SiteSetting
from core.services import runtime_settings, secret_settings
from stats.services import cfbd_key_check
from stats.services.cfbd_errors import (
    CfbdNotConfiguredError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)

CFBD_KEY = "CFBD_API_KEY"

MASKED_VALUE = "(set)"
UNSET_VALUE = "(not set)"


class SiteSettingForm(forms.ModelForm[SiteSetting]):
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
class SiteSettingAdmin(WritableModelAdmin[SiteSetting]):
    """Saved runtime settings, plus a table of every effective value."""

    writable_reason = "Staff set runtime settings (secrets go through set_secret)."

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
        # Secrets are managed on their own page, so ciphertext never lists here.
        known = [s.key for s in RUNTIME_SETTINGS if not s.secret]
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
    def get_urls(self) -> list[URLPattern]:
        """Add the page where staff manage the CFBD key."""
        custom = path(
            "cfbd-key/",
            self.admin_site.admin_view(self.cfbd_key_view),
            name="core_sitesetting_cfbd_key",
        )
        return [custom, *super().get_urls()]

    def cfbd_key_view(self, request: HttpRequest) -> HttpResponse:
        """Show the masked CFBD key, and set, clear or test it.

        Changing the key needs the change permission; viewing needs view.
        """
        url = reverse("admin:core_sitesetting_cfbd_key")
        if not (
            self.has_view_permission(request) or self.has_change_permission(request)
        ):
            return HttpResponse(status=403)
        if request.method == "POST":
            if not self.has_change_permission(request):
                return HttpResponse(status=403)
            return self._handle_cfbd_post(request, url)
        return self._render_cfbd_page(request, CfbdKeyForm())

    def _handle_cfbd_post(self, request: HttpRequest, url: str) -> HttpResponse:
        """Apply the posted action and redirect, or redisplay an invalid form."""
        action = request.POST.get("action")
        if action == "test":
            self._test_key(request)
            return HttpResponseRedirect(url)
        if runtime_settings.resolve(CFBD_KEY).read_only:
            messages.error(request, "The key is set by the environment.")
            return HttpResponseRedirect(url)
        if action == "clear":
            secret_settings.clear_secret(CFBD_KEY)
            messages.success(request, "The saved CFBD key was removed.")
        else:
            form = CfbdKeyForm(request.POST)
            if not form.is_valid():
                return self._render_cfbd_page(request, form)
            secret_settings.set_secret(CFBD_KEY, form.cleaned_data["api_key"])
            messages.success(request, "The CFBD key was saved.")
        return HttpResponseRedirect(url)

    def _test_key(self, request: HttpRequest) -> None:
        """Call ``/info`` once and report the outcome as a message."""
        try:
            result = cfbd_key_check.check_key()
        except CfbdNotConfiguredError:
            messages.error(request, "No CFBD key is set.")
        except CfbdQuotaExhaustedError as exc:
            messages.error(
                request,
                f"The CFBD quota is spent until {exc.exhausted_until:%Y-%m-%d %H:%M} UTC.",
            )
        except CfbdRequestError as exc:
            if exc.status_code in {401, 403}:
                messages.error(request, "CFBD rejected the key.")
            else:
                messages.error(request, "Could not reach CFBD; try again later.")
        else:
            remaining = (
                "unknown" if result.remaining_calls is None else result.remaining_calls
            )
            messages.success(
                request,
                f"The key works. Tier: {result.tier}. Calls remaining: {remaining}.",
            )

    def _render_cfbd_page(
        self, request: HttpRequest, form: CfbdKeyForm
    ) -> HttpResponse:
        """Render the key page with the masked state."""
        source, masked = secret_settings.stored_state(CFBD_KEY)
        context: dict[str, Any] = {
            **self.admin_site.each_context(request),
            "title": "CFBD API key",
            "opts": self.model._meta,  # admin templates read opts
            "form": form,
            "masked": masked,
            "source": source.value if source is not None else "",
            "read_only": runtime_settings.resolve(CFBD_KEY).read_only,
            "can_change": self.has_change_permission(request),
        }
        return TemplateResponse(
            request, "admin/core/sitesetting/cfbd_key.html", context
        )

    @override
    def changelist_view(
        self, request: HttpRequest, extra_context: dict[str, str] | None = None
    ) -> TemplateResponse:
        """Add the table of every runtime setting and its source."""
        saved = dict(SiteSetting.objects.values_list("key", "pk"))
        rows = [
            {
                "key": item.setting.key,
                "value": _display_value(item),
                "source": item.source.value,
                "read_only": item.read_only,
                "description": item.setting.description,
                "edit_url": self._edit_url(item, saved),
            }
            for item in runtime_settings.resolve_all()
        ]
        context: dict[str, Any] = {**(extra_context or {}), "effective_settings": rows}
        return cast(TemplateResponse, super().changelist_view(request, context))

    def _edit_url(
        self, item: runtime_settings.ResolvedSetting, saved: dict[str, int]
    ) -> str | None:
        """Return where to change a setting, or ``None`` when the env sets it.

        A setting with no saved row opens the add form with its key and
        current value filled in, so every editable setting has a way in.
        """
        if item.read_only:
            return None
        key = item.setting.key
        if item.setting.secret:
            return reverse("admin:core_sitesetting_cfbd_key")
        if key in saved:
            return reverse("admin:core_sitesetting_change", args=[saved[key]])
        query = urlencode({"key": key, "value": item.setting.serialize(item.value)})
        return f"{reverse('admin:core_sitesetting_add')}?{query}"


def _display_value(item: runtime_settings.ResolvedSetting) -> str:
    """Return the value as text, never revealing a secret."""
    if item.setting.secret:
        return MASKED_VALUE if item.value else UNSET_VALUE
    return item.setting.serialize(item.value)
