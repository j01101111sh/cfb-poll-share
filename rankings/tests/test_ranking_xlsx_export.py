"""Tests for the Excel and Reddit exports of a ranking (E11-08)."""

import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from django.core.cache import cache
from django.http import HttpResponse
from django.test import Client, override_settings
from django.urls import reverse
from django.utils.text import slugify

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig, Visibility
from rankings.services.reddit_post import escape_markdown, reddit_post
from rankings.tests.support_results import SEASON, build_ranking
from stats.models import PollType
from stats.tests.factories import (
    GameFactory,
    PollEntryFactory,
    PollFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

GOLDEN = Path(__file__).parent / "golden" / "reddit_post.md"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Results are cached by recipe, so start every test with an empty cache."""
    cache.clear()


def _login(user: User | None) -> Client:
    """Return a client signed in as ``user``, or anonymous."""
    client = Client()
    if user is not None:
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _xlsx(config: RankingConfig) -> str:
    """Return the export URL for Excel."""
    return reverse("rankings:export", args=[config.slug]) + "?format=xlsx"


def _reddit(config: RankingConfig, query: str = "") -> str:
    """Return the Reddit post URL."""
    return reverse("rankings:reddit", args=[config.slug]) + query


def _sheet(response: HttpResponse) -> str:
    """Return the first worksheet XML of an Excel response."""
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return archive.read("xl/worksheets/sheet1.xml").decode()


def _staff() -> User:
    """Return a staff member."""
    return UserFactory.create(is_staff=True)


# --- Excel ---


def test_owner_downloads_xlsx_with_numbers_and_filename() -> None:
    """Rank and composite are numeric cells; the filename has entity, season, UTC."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    response = _login(fixture.config.owner).get(_xlsx(fixture.config))
    assert response.status_code == 200
    assert "spreadsheetml.sheet" in response["Content-Type"]
    match = re.search(
        rf'filename="{re.escape(slugify(f"ranking-{fixture.config.slug}"))}-{SEASON}-\d{{8}}T\d{{6}}Z\.xlsx"',
        response["Content-Disposition"],
    )
    assert match is not None
    sheet = _sheet(response)
    assert re.search(r'<c r="A2"[^>]*><v>1</v></c>', sheet)
    assert 'state="frozen"' in sheet


def test_xlsx_includes_poll_rank_and_delta() -> None:
    """Poll columns appear as numbers where the results page shows them."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    poll = PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"], rank=4)
    response = _login(fixture.config.owner).get(_xlsx(fixture.config))
    sheet = _sheet(response)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        strings = archive.read("xl/sharedStrings.xml").decode()
    assert "ap_rank" in strings
    assert "ap_delta" in strings
    assert "<v>4</v>" in sheet  # the AP rank
    assert "<v>3</v>" in sheet  # three places above the poll


def test_xlsx_text_that_looks_like_a_formula_is_not_one() -> None:
    """A team named like a formula is stored as a string, with no formula cell."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    team = fixture.teams["Alpha"].team
    team.school = "=HYPERLINK(1)"
    team.save()
    response = _login(fixture.config.owner).get(_xlsx(fixture.config))
    sheet = _sheet(response)
    assert "<f>" not in sheet
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "=HYPERLINK(1)" in archive.read("xl/sharedStrings.xml").decode()


def test_other_exports_do_not_offer_excel() -> None:
    """Leaderboard exports are unbounded, so Excel stays a ranking-only choice."""
    response = _login(UserFactory.create()).get("/leaderboards/export/?format=xlsx")
    assert response.status_code == 400


@pytest.mark.parametrize("url_for", [_xlsx, _reddit])
def test_access_rules_match_the_ranking_page(
    url_for: Callable[[RankingConfig], str],
) -> None:
    """Anonymous goes to sign in; members and staff open it; a hidden one is closed."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    config = fixture.config
    url = url_for(config)
    assert _login(None).get(url).status_code == 302
    assert _login(UserFactory.create()).get(url).status_code == 200
    assert _login(_staff()).get(url).status_code == 200
    assert _login(config.owner).get(url).status_code == 200
    config.hidden_by_staff = True
    config.save()
    assert _login(UserFactory.create()).get(url).status_code == 403
    assert _login(_staff()).get(url).status_code == 200
    assert _login(config.owner).get(url).status_code == 200


@pytest.mark.parametrize("url_for", [_xlsx, _reddit])
def test_unknown_ranking_is_404(url_for: Callable[[RankingConfig], str]) -> None:
    """A slug that does not exist answers 404."""
    config = build_ranking().config
    url = url_for(config).replace(config.slug, "nope")
    assert _login(UserFactory.create()).get(url).status_code == 404


# --- Reddit ---


def test_escape_markdown_neutralises_table_and_link_syntax() -> None:
    """Pipes, brackets, emphasis and newlines cannot break out of a cell."""
    assert escape_markdown("A|B") == r"A\|B"
    assert escape_markdown("[x](http://e.com)") == r"\[x\]\(http://e.com\)"
    assert escape_markdown("*bold* _it_ `c`") == r"\*bold\* \_it\_ \`c\`"
    assert escape_markdown("Texas A&M") == r"Texas A\&M"
    assert escape_markdown("two\nlines\r\n") == "two lines"


@override_settings(APP_BASE_URL="https://cfb.example.test", SITE_NAME="Poll Share")
def test_reddit_post_matches_the_golden_file() -> None:
    """The whole post, record, score, poll change and footer, is stable text."""
    fixture = build_ranking(
        visibility=Visibility.INSTANCE_PUBLIC, title="Fans | Best [of] 2031"
    )
    RankingConfig.objects.filter(pk=fixture.config.pk).update(slug="golden1")
    config = RankingConfig.objects.get(pk=fixture.config.pk)
    poll = PollFactory.create(season_id=SEASON, poll_type=PollType.AP, week=3)
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Alpha"], rank=4)
    PollEntryFactory.create(poll=poll, team_season=fixture.teams["Bravo"], rank=1)
    other = fixture.teams["Charlie"]
    other.team.school = "Texas A&M"
    other.team.save()
    GameFactory.create(
        season_id=SEASON,
        home_team_season=fixture.teams["Alpha"],
        away_team_season=other,
        completed=True,
        home_points=31,
        away_points=10,
    )
    post = reddit_post(config)
    assert post.text == GOLDEN.read_text()


def test_footer_links_only_a_ranking_everyone_can_open() -> None:
    """A link-only or hidden ranking never writes its permalink into the post."""
    public = build_ranking(visibility=Visibility.INSTANCE_PUBLIC).config
    assert public.slug in reddit_post(public).text
    public.hidden_by_staff = True
    assert public.slug not in reddit_post(public).text
    private = RankingConfig.objects.get(pk=public.pk)
    private.hidden_by_staff = False
    private.visibility = Visibility.LINK_ONLY
    assert private.slug not in reddit_post(private).text


def test_page_shows_a_readonly_textarea_and_copy_button() -> None:
    """The post is in a read-only box with a copy button and a download link."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    page = _login(fixture.config.owner).get(_reddit(fixture.config)).content.decode()
    assert re.search(r"<textarea[^>]*\breadonly\b", page)
    assert 'data-copy-target="reddit-post"' in page
    assert "download=1" in page


def test_download_is_markdown_with_a_filename_and_counts_toward_the_limit() -> None:
    """``?download=1`` sends a ``.md`` attachment; past the limit it answers 429."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    owner = fixture.config.owner
    client = _login(owner)
    response = client.get(_reddit(fixture.config, "?download=1"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/markdown")
    assert re.search(
        rf'filename="ranking-.*-reddit-{SEASON}-\d{{8}}T\d{{6}}Z\.md"',
        response["Content-Disposition"],
    )
    assert b"| Rank | Team |" in response.content
    for _ in range(25):
        response = client.get(_reddit(fixture.config, "?download=1"))
    assert response.status_code == 429
    assert "Retry-After" in response


def test_refused_download_costs_nothing() -> None:
    """A hidden ranking is refused before the limit, so nothing is counted."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC, hidden_by_staff=True)
    member = _login(UserFactory.create())
    for _ in range(25):
        assert member.get(_reddit(fixture.config, "?download=1")).status_code == 403


def test_ranking_page_offers_excel_and_reddit_links() -> None:
    """The results section lists CSV, Excel, JSON and the Reddit post."""
    fixture = build_ranking(visibility=Visibility.INSTANCE_PUBLIC)
    page = (
        _login(fixture.config.owner)
        .get(reverse("rankings:detail", args=[fixture.config.slug]))
        .content.decode()
    )
    assert "format=xlsx" in page
    assert ">Excel<" in page
    assert reverse("rankings:reddit", args=[fixture.config.slug]) in page
