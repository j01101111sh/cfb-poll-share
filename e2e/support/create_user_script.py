"""Create one account, for ``manage.py shell -c`` in the stack.

Lets a test module start from a known account without first running the UI
journey that makes it (see ``e2e/support/accounts.py``). Reads ``E2E_USERNAME``,
``E2E_PASSWORD``, ``E2E_DISPLAY_NAME`` and ``E2E_ROLE`` (``admin`` or
``member``) from the environment. Safe to run twice: an existing username is
left alone.
"""

import os

from accounts.models import User

username = os.environ["E2E_USERNAME"]
if not User.objects.filter(username=username).exists():
    if os.environ["E2E_ROLE"] == "admin":
        User.objects.create_superuser(
            username=username, email=None, password=os.environ["E2E_PASSWORD"]
        )
    else:
        User.objects.create_user(
            username=username,
            password=os.environ["E2E_PASSWORD"],
            display_name=os.environ["E2E_DISPLAY_NAME"],
        )
print(f"ready {username}")  # noqa: T201  # the caller reads this line
