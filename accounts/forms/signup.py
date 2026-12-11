"""The public signup form, used when registration is open."""

from django.contrib.auth.forms import UserCreationForm, UsernameField

from accounts.models import User


class SignupForm(UserCreationForm):  # ty: ignore[missing-type-argument]  # not subscriptable at runtime
    """Username, display name and a confirmed password.

    ``UserCreationForm`` runs the configured password validators and rejects
    usernames that differ only by case or Unicode normalisation.
    """

    class Meta:  # ty: ignore[incompatible-attribute-override]  # Django's own Meta pattern
        """Form options."""

        model = User
        fields = ("username", "display_name")
        field_classes = {"username": UsernameField}  # noqa: RUF012  # Django's own Meta pattern
