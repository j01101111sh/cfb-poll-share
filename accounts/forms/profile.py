"""The profile settings form."""

from zoneinfo import available_timezones

from django import forms

from accounts.models import User

# UTC first, then every other IANA zone alphabetically. The tz database does not
# change while the process runs, so this is computed once.
TIME_ZONE_CHOICES: list[tuple[str, str]] = [
    (zone, zone) for zone in ["UTC", *sorted(available_timezones() - {"UTC"})]
]


class ProfileForm(forms.ModelForm[User]):
    """Edit the display name and display time zone of one's own account."""

    time_zone = forms.ChoiceField(
        label="Time zone",
        help_text="Game times are shown in this zone. They are stored in UTC.",
        choices=TIME_ZONE_CHOICES,
    )

    class Meta:
        """Form options."""

        model = User
        fields = ("display_name", "time_zone")
