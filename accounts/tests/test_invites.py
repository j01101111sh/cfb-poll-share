"""Tests for creating and redeeming invites (service layer)."""

import threading
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, connections
from django.utils import timezone

from accounts.models import Invite, InviteRedemption, User
from accounts.services.invites import (
    INVALID_INVITE_MESSAGE,
    InvalidInviteError,
    create_invite,
    find_usable_invite,
    redeem_invite,
)
from accounts.services.reset_links import hash_token
from accounts.tests.factories import InviteFactory, UserFactory
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

_counter = iter(range(10_000))


def join(token: str) -> User:
    """Redeem ``token`` with a fresh, unique username and a random password."""
    n = next(_counter)
    return redeem_invite(
        token,
        username=f"invitee{n}",
        email=f"invitee{n}@example.com",
        password=new_password(),
    )


def test_create_stores_only_the_hash(frozen_now) -> None:  # noqa: ANN001  # fixture yields a datetime
    """The database never holds the token, and the token is long and random."""
    creator = UserFactory.create()
    issued = create_invite(created_by=creator, expires_in=timedelta(days=3), note="Sam")
    assert len(issued.token) >= 40
    assert issued.invite.token_hash == hash_token(issued.token)
    assert not Invite.objects.filter(token_hash=issued.token).exists()
    assert issued.invite.expires_at == frozen_now + timedelta(days=3)
    assert issued.invite.max_uses == 1
    assert issued.invite.use_count == 0
    assert issued.invite.note == "Sam"
    assert issued.url == f"http://localhost:8000/accounts/invite/{issued.token}/"


def test_tokens_are_distinct() -> None:
    """Each invite gets its own token."""
    first = create_invite(created_by=None, expires_in=timedelta(days=1))
    second = create_invite(created_by=None, expires_in=timedelta(days=1))
    assert first.token != second.token


@pytest.mark.parametrize("max_uses", [0, -1])
def test_create_rejects_bad_max_uses(max_uses: int) -> None:
    """A limit below one is refused."""
    with pytest.raises(ValueError, match="max_uses"):
        create_invite(created_by=None, expires_in=timedelta(days=1), max_uses=max_uses)


def test_create_rejects_non_positive_expiry() -> None:
    """An invite that is already expired is refused."""
    with pytest.raises(ValueError, match="expires_in"):
        create_invite(created_by=None, expires_in=timedelta(0))


def test_database_rejects_zero_max_uses() -> None:
    """The check constraint backs up the service."""
    with pytest.raises(IntegrityError):
        InviteFactory.create(max_uses=0)


def test_redeem_creates_account_and_redemption() -> None:
    """A use creates the user, links it to the inviter and records the use."""
    creator = UserFactory.create()
    issued = create_invite(created_by=creator, expires_in=timedelta(days=1))
    password = new_password()
    user = redeem_invite(
        issued.token,
        username="newbie",
        email="newbie@example.com",
        password=password,
        display_name="New Bie",
    )
    assert user.check_password(password)
    assert user.invited_by == creator
    assert user.display_name == "New Bie"
    issued.invite.refresh_from_db()
    assert issued.invite.use_count == 1
    redemption = InviteRedemption.objects.get()
    assert (redemption.invite, redemption.user) == (issued.invite, user)


def test_single_use_invite_works_once() -> None:
    """The second use of a single-use invite fails and creates nothing."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1))
    join(issued.token)
    with pytest.raises(InvalidInviteError):
        join(issued.token)
    assert User.objects.count() == 1


def test_multi_use_invite_stops_at_the_limit() -> None:
    """An invite with ``max_uses=2`` creates two accounts, not three."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1), max_uses=2)
    join(issued.token)
    join(issued.token)
    with pytest.raises(InvalidInviteError):
        join(issued.token)
    assert InviteRedemption.objects.count() == 2


def test_unlimited_invite_keeps_working() -> None:
    """A blank limit never runs out."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1), max_uses=None)
    for _ in range(5):
        join(issued.token)
    issued.invite.refresh_from_db()
    assert issued.invite.use_count == 5


def test_invite_works_until_it_expires(clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """An invite is usable just before its expiry and dead at it."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1))
    clock.shift(timedelta(hours=23, minutes=59))
    assert find_usable_invite(issued.token) is not None
    clock.shift(timedelta(minutes=1))
    assert find_usable_invite(issued.token) is None
    with pytest.raises(InvalidInviteError):
        join(issued.token)


def test_revoked_invite_cannot_be_used() -> None:
    """Revoking an invite stops redemption."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1))
    Invite.objects.filter(pk=issued.invite.pk).update(revoked_at=timezone.now())
    assert find_usable_invite(issued.token) is None
    with pytest.raises(InvalidInviteError):
        join(issued.token)


def test_every_failure_gives_the_same_message() -> None:
    """Unknown, expired, revoked and used-up tokens are indistinguishable."""
    now = timezone.now()
    tokens = {name: new_password() for name in ("expired", "revoked", "used-up")}
    InviteFactory.create(token=tokens["expired"], expires_at=now - timedelta(days=1))
    InviteFactory.create(token=tokens["revoked"], revoked_at=now)
    InviteFactory.create(token=tokens["used-up"], use_count=1)
    messages = set()
    for token in (new_password(), *tokens.values()):
        with pytest.raises(InvalidInviteError) as caught:
            join(token)
        messages.add(str(caught.value))
    assert messages == {INVALID_INVITE_MESSAGE}


def test_rejected_details_do_not_spend_the_invite() -> None:
    """A taken username or weak password leaves the invite usable."""
    UserFactory.create(username="taken")
    issued = create_invite(created_by=None, expires_in=timedelta(days=1))
    with pytest.raises(ValidationError):
        redeem_invite(
            issued.token,
            username="taken",
            email="a@example.com",
            password=new_password(),
        )
    weak_password = "1" * 3  # too short and numeric for the validators
    with pytest.raises(ValidationError):
        redeem_invite(
            issued.token,
            username="fresh",
            email="b@example.com",
            password=weak_password,
        )
    issued.invite.refresh_from_db()
    assert issued.invite.use_count == 0
    assert not InviteRedemption.objects.exists()
    join(issued.token)


def test_deleting_the_creator_keeps_the_invite() -> None:
    """The invite and its redemptions survive the creator's deletion."""
    creator = UserFactory.create()
    issued = create_invite(
        created_by=creator, expires_in=timedelta(days=1), max_uses=None
    )
    user = join(issued.token)
    creator.delete()
    issued.invite.refresh_from_db()
    user.refresh_from_db()
    assert issued.invite.created_by is None
    assert user.invited_by is None
    assert issued.invite.redemptions.count() == 1


def test_logs_never_contain_the_token(caplog: pytest.LogCaptureFixture) -> None:
    """Creating and redeeming log ids only, never the secret."""
    with caplog.at_level("DEBUG"):
        issued = create_invite(created_by=None, expires_in=timedelta(days=1))
        join(issued.token)
        with pytest.raises(InvalidInviteError):
            join(issued.token)
    assert issued.token not in caplog.text


@pytest.mark.django_db(transaction=True)
def test_simultaneous_use_of_single_use_invite_creates_one_account() -> None:
    """Two threads race for one single-use invite; exactly one wins."""
    issued = create_invite(created_by=None, expires_in=timedelta(days=1))
    barrier = threading.Barrier(2)
    results: list[User | InvalidInviteError] = []
    lock = threading.Lock()

    def attempt(name: str) -> None:
        """Wait for the other thread, then try to redeem."""
        try:
            barrier.wait(timeout=10)
            outcome: User | InvalidInviteError = redeem_invite(
                issued.token,
                username=name,
                email=f"{name}@example.com",
                password=new_password(),
            )
        except InvalidInviteError as error:
            outcome = error
        finally:
            connections.close_all()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=attempt, args=(f"racer{i}",)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(type(r).__name__ for r in results) == ["InvalidInviteError", "User"]
    assert User.objects.count() == 1
    assert InviteRedemption.objects.count() == 1
    issued.invite.refresh_from_db()
    assert issued.invite.use_count == 1
    assert connection.is_usable()  # ty: ignore[redundant-condition]  # stubs type is_usable() as None
