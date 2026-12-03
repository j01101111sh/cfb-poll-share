"""Factory for the project's user model."""

import factory
from factory.django import DjangoModelFactory, Password

from accounts.models import User

# Every factory-made user shares this password so tests can log in with it.
DEFAULT_PASSWORD = "test-password"  # nosec B105  # fixed test-only password


class UserFactory(DjangoModelFactory[User]):
    """Build an active, non-staff user with a unique username and email.

    Use ``UserFactory(staff=True)`` for a staff user and
    ``UserFactory(superuser=True)`` for a superuser.
    """

    class Meta:
        """Factory options."""

        model = User

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda user: f"{user.username}@example.com")
    first_name = factory.Faker("first_name")
    last_name = factory.Faker("last_name")
    display_name = factory.LazyAttribute(
        lambda user: f"{user.first_name} {user.last_name}"
    )
    invited_by = None
    is_active = True
    password = Password(DEFAULT_PASSWORD)

    class Params:
        """Traits that switch on staff or superuser rights."""

        staff = factory.Trait(is_staff=True)
        superuser = factory.Trait(is_staff=True, is_superuser=True)
