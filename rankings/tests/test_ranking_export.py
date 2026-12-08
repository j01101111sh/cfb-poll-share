"""Tests for the ranking results export (E11-05)."""

import csv
import io
import json

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils.text import slugify

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.exports import read_stream
from rankings.models import RankingConfig, Visibility
from rankings.services import access
from rankings.tests.support_results import SEASON, build_ranking
from stats.models import PollType
from stats.tests.factories import PollEntryFactory, PollFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Results are cached by recipe, so start every test with an empty cache."""
    cache.clear()


def _url(config: RankingConfig) -> str:
    """Return the export URL of ``config``."""
    return reverse("rankings:export", args=[config.slug])


def _login(user: User | None) -> Client:
    """Return a client signed in as ``user``, or anonymous."""
    client = Client()
    if user is not None:
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_owner_exports_ranked_rows_with_contributions_and_poll_deltas() -> None:
    """Rows carry rank, composite, each component and the poll rank and delta."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    poll = PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"], rank=4)
    owner = fixture.config.owner
    assert owner is not None
    response = _login(owner).get(_url(fixture.config))
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(read_stream(response))))
    assert [r["team"] for r in rows] == ["Alpha", "Bravo", "Charlie"]
    assert [r["rank"] for r in rows] == ["1", "2", "3"]
    assert float(rows[0]["composite"]) > float(rows[2]["composite"])
    assert "contribution_team.pts_test" in rows[0]
    assert rows[0]["ap_rank"] == "4"
    assert rows[0]["ap_delta"] == "3"  # ranked 3 places above the poll
    assert rows[1]["ap_rank"] == ""
    assert (
        f"{slugify(f'ranking-{fixture.config.slug}')}-{SEASON}-"
        in response["Content-Disposition"]
    )


def test_json_formats_and_poll_filter() -> None:
    """``poll=`` limits the poll columns the same way as the page."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    for poll_type in (PollType.AP, PollType.COACHES):
        PollEntryFactory.create(
            poll=PollFactory.create(season_id=SEASON, poll_type=poll_type, week=3),
            team_season=fixture.teams["Alpha"],
            rank=1,
        )
    client = _login(fixture.config.owner)
    both = json.loads(read_stream(client.get(_url(fixture.config), {"format": "json"})))
    assert "ap_rank" in both[0]
    assert "coaches_rank" in both[0]
    one = json.loads(
        read_stream(client.get(_url(fixture.config), {"format": "json", "poll": "ap"}))
    )
    assert "ap_rank" in one[0]
    assert "coaches_rank" not in one[0]


@pytest.mark.parametrize(
    ("who", "status"),
    [
        ("owner", 200),
        ("other", 200),
        ("staff", 200),
        ("anonymous", 302),
    ],
)
def test_visible_ranking_access(who: str, status: int) -> None:
    """Anyone signed in may export a ranking they can open; anonymous may not."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    users = {
        "owner": fixture.config.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(is_staff=True),
        "anonymous": None,
    }
    assert _login(users[who]).get(_url(fixture.config)).status_code == status


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 200), ("staff", 200), ("other", 403)],
)
def test_hidden_ranking_follows_the_page_rules(who: str, status: int) -> None:
    """A ranking staff hid is exportable only by its owner and staff."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    staff = UserFactory.create(is_staff=True)
    access.set_hidden(staff, fixture.config, hidden=True)
    users = {
        "owner": fixture.config.owner,
        "staff": staff,
        "other": UserFactory.create(),
    }
    assert _login(users[who]).get(_url(fixture.config)).status_code == status


def test_unknown_slug_is_404() -> None:
    """A ranking that does not exist answers 404."""
    response = _login(UserFactory.create()).get(
        reverse("rankings:export", args=["nope"])
    )
    assert response.status_code == 404
