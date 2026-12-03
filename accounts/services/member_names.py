"""How a member is named wherever other people see them."""

from accounts.models import User

# Shown in place of a member whose account was deleted.
FORMER_MEMBER_NAME = "Former member"


def member_name(user: User | None) -> str:
    """Return the name to show for ``user``, or "Former member" when ``None``.

    Anything that records an owner (a ranking, a model, a pick) must point at
    ``settings.AUTH_USER_MODEL`` with ``on_delete=models.SET_NULL`` and
    ``null=True``. Deleting an account then keeps the graded row and this
    function names its owner, so history is never rewritten or removed.
    """
    return FORMER_MEMBER_NAME if user is None else user.public_name
