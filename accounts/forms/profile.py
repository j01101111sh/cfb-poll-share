"""The profile settings form."""

from typing import override
from zoneinfo import available_timezones

from django import forms
from django.forms.renderers import BaseRenderer
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from accounts.models import User

# UTC first, then every other IANA zone alphabetically. The tz database does not
# change while the process runs, so this is computed once.
TIME_ZONE_CHOICES: list[tuple[str, str]] = [
    (zone, zone) for zone in ["UTC", *sorted(available_timezones() - {"UTC"})]
]


class TimeZoneWidget(forms.TextInput):
    """A text box that suggests IANA zones from a native ``<datalist>``.

    The browser filters the suggestions as the member types, so it is searchable
    with no JavaScript of ours. Without any scripting it is still a plain text
    field, and the form's choice validation rejects names that are not zones.
    """

    list_id = "time-zone-options"

    def __init__(self, choices: list[tuple[str, str]]) -> None:
        """Remember the zones to suggest and wire the input to its list."""
        super().__init__(
            attrs={
                "list": self.list_id,
                "autocomplete": "off",
                "autocapitalize": "none",
                "spellcheck": "false",
                "placeholder": "Start typing, e.g. Chicago",
            }
        )
        self.choices = choices

    @override
    def render(
        self,
        name: str,
        value: object,
        attrs: dict[str, str] | None = None,
        renderer: BaseRenderer | None = None,
    ) -> SafeString:
        """Render the input followed by the datalist of zone names."""
        input_html = super().render(name, value, attrs, renderer)
        options = format_html_join(
            "", '<option value="{}"></option>', ((z,) for z, _ in self.choices)
        )
        return format_html(
            '{}<datalist id="{}">{}</datalist>', input_html, self.list_id, options
        )


class ProfileForm(forms.ModelForm[User]):
    """Edit the display name and display time zone of one's own account."""

    time_zone = forms.ChoiceField(
        label="Time zone",
        help_text="Game times are shown in this zone. They are stored in UTC.",
        choices=TIME_ZONE_CHOICES,
        widget=TimeZoneWidget(TIME_ZONE_CHOICES),
    )

    class Meta:
        """Form options."""

        model = User
        fields = ("display_name", "time_zone")
