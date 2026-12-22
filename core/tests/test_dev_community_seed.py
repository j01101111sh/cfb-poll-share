"""Tests for the demo community seed (users, rankings, models, forum, comments)."""

from collections import Counter
from collections.abc import Generator
from io import StringIO

import pytest
from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import Client, override_settings
from django.urls import reverse
from pytest_django.fixtures import Settings
from pytest_django.plugin import DjangoDbBlocker

from accounts.models import STAFF_ONLY_KINDS, Notification, User
from accounts.tests.factories import UserFactory
from conftest import AMBIENT_ENV_VARS, RUNTIME_SETTING_ENV_VARS
from core.models import Favorite
from core.services.dev_community.demo_schedule import (
    BOX_SCORE_KEYS,
    ID_BASE,
)
from core.services.dev_community.models_info import MODEL_NAMES
from core.services.dev_community.users import DEMO_LOGIN_PHRASE
from forum.models import Category, Post, PostReport, PostRevision, Thread
from forum.models.category import CategoryAccess
from predictions.models import (
    AuditEventKind,
    Bracket,
    GradeResult,
    HumanBracket,
    MissedLock,
    ModelAuditEvent,
    ModelComment,
    ModelCommentReport,
    Pick,
    PredictiveModel,
    SeasonProjection,
    TeamScoreSnapshot,
)
from predictions.services.audit import all_picks_locked_before_kickoff
from rankings.models import GroupPollRelease, Mode, RankingConfig, Visibility
from stats.models import BettingLine, Game, SavedLeaderboardView, TeamGameStat
from stats.services import seed_dev_data
from stats.services import sync_teams as teams_module
from stats.services.seed_game_efficiency import KEYS as EFFICIENCY_KEYS

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.slow,
    pytest.mark.xdist_group("community-seed"),
]


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace logo downloads (a network call) with a no-op."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


@pytest.fixture(autouse=True)
def dev_settings(settings: Settings) -> None:
    """Make the seed guard see the test settings module."""
    settings.SETTINGS_MODULE = "config.settings.test"


@pytest.fixture(scope="module")
def seeded_database(
    django_db_setup: None, django_db_blocker: DjangoDbBlocker
) -> Generator[None]:
    """Seed the recorded sample and the community once for the whole module.

    The seed takes 10 to 30 seconds, so the tests that only read its result
    share one run inside an outer transaction that is rolled back at the end.
    Each test still gets its own savepoint from the ``db`` fixture, so a test
    that changes rows cannot affect the next one.
    """
    with pytest.MonkeyPatch.context() as patch:
        # The autouse function fixtures have not run yet at module scope, so
        # repeat what they and conftest.py set up for the seed command.
        for name in (*AMBIENT_ENV_VARS, *RUNTIME_SETTING_ENV_VARS):
            patch.delenv(name, raising=False)
        patch.setenv("FEATURE_PLAYER_STATS", "true")
        patch.setattr(teams_module, "download_logo", lambda team, url: None)
        with (
            django_db_blocker.unblock(),
            override_settings(SETTINGS_MODULE="config.settings.test"),
            transaction.atomic(),
        ):
            call_command("seed_dev_data", stdout=StringIO())
            yield
            transaction.set_rollback(True)


@pytest.fixture
def seeded(seeded_database: None) -> None:
    """Give a test the seeded database (shared by the tests in this module)."""


def _row_counts() -> dict[str, int]:
    """Return the number of rows of every model, by label."""
    return {
        model._meta.label: model.objects.count()
        for model in apps.get_models()
        if model._meta.managed and not model._meta.proxy
    }


def test_running_the_seed_twice_changes_nothing(seeded: None) -> None:
    """A second run finds every row by its stable key and adds none."""
    first = _row_counts()
    call_command("seed_dev_community", stdout=StringIO())
    assert _row_counts() == first


def test_each_admin_gets_one_member_notification(seeded: None) -> None:
    """An admin who exists when the seed runs gets one, and only one."""
    admin = UserFactory.create(is_staff=True, is_superuser=True)
    staff = UserFactory.create(is_staff=True)
    first, second = StringIO(), StringIO()
    call_command("seed_dev_community", stdout=first)
    call_command("seed_dev_community", stdout=second)
    note = Notification.objects.get(recipient=admin)
    assert note.kind not in STAFF_ONLY_KINDS
    assert note.read_at is None
    assert note.link.startswith("/forum/t/")
    assert not Notification.objects.filter(recipient=staff).exists()
    assert "No admin account yet" not in second.getvalue()


def test_the_seed_says_when_there_is_no_admin(seeded: None) -> None:
    """Without an admin the output says how to get the notification later."""
    out = StringIO()
    call_command("seed_dev_community", stdout=out)
    assert "No admin account yet" in out.getvalue()


def test_the_seed_makes_no_cfbd_calls(seeded: None) -> None:
    """The community seed reads the warehouse only."""
    assert apps.get_model("stats", "ApiCallLog").objects.count() == 0


def test_demo_accounts_use_the_documented_password(seeded: None) -> None:
    """Members sign in with the shared dev password; staff can moderate."""
    ava = User.objects.get(username="demo-ava")
    assert ava.check_password(DEMO_LOGIN_PHRASE)
    staff = User.objects.get(username="demo-staff")
    assert staff.is_staff
    assert staff.has_perm("accounts.manage_invites")
    assert not ava.is_staff


def test_every_ranking_mode_has_two_and_visibility_is_mixed(seeded: None) -> None:
    """At least two rankings of each mode, owned by different members."""
    modes = Counter(RankingConfig.objects.values_list("mode", flat=True))
    for mode in Mode:
        assert modes[mode] >= 2, mode
    visibilities = set(RankingConfig.objects.values_list("visibility", flat=True))
    assert visibilities == {Visibility.INSTANCE_PUBLIC, Visibility.LINK_ONLY}
    owners = set(RankingConfig.objects.values_list("owner__username", flat=True))
    assert len(owners) >= 3


def test_special_rankings_exist(seeded: None) -> None:
    """Consensus, adjusted, forked and group-poll rankings are all there."""
    assert RankingConfig.objects.exclude(combine_method="").count() >= 2
    assert RankingConfig.objects.filter(adjusted_from__isnull=False).exists()
    assert RankingConfig.objects.filter(forked_from__isnull=False).exists()
    release = GroupPollRelease.objects.get()
    assert release.ballots.count() >= 2


def test_every_model_state_is_present(seeded: None) -> None:
    """Draft, pre-season locked, missed lock, fork, audit log, projection, brackets."""
    models = {m.name: m for m in PredictiveModel.objects.all() if m.version == 1}
    assert set(models) >= set(MODEL_NAMES)
    assert models["Pace Draft"].first_locked_at is None
    main = models["Ground Game Rater"]
    first_kickoff = Game.objects.order_by("start_date").first()
    assert first_kickoff is not None
    assert first_kickoff.start_date is not None
    assert main.first_locked_at is not None
    assert main.first_locked_at < first_kickoff.start_date
    assert GradeResult.objects.filter(pick__model=main).exists()
    assert Pick.objects.filter(model=main, status="pick").exists()
    assert MissedLock.objects.filter(model=models["Late Bloomer"]).exists()
    fork = PredictiveModel.objects.get(base_slug=main.base_slug, version=2)
    assert fork.parent == main
    kinds = set(ModelAuditEvent.objects.values_list("kind", flat=True))
    assert {AuditEventKind.CLASSIFIED, AuditEventKind.LOCKED} <= kinds
    assert AuditEventKind.FORKED in kinds
    assert SeasonProjection.objects.filter(model=main).exists()
    assert Bracket.objects.filter(model=main).count() == 1
    assert HumanBracket.objects.count() == 2


def test_seeded_models_never_see_the_future(seeded: None) -> None:
    """No-lookahead: every pick, snapshot and lock came before its kickoff."""
    locked = PredictiveModel.objects.filter(first_locked_at__isnull=False)
    assert locked.count() >= 3
    for model in locked:
        assert all_picks_locked_before_kickoff(model), model.slug
        for pick in Pick.objects.filter(model=model).select_related("game"):
            kickoff = pick.game.start_date
            assert kickoff is not None
            assert pick.created_at < kickoff
            assert model.created_at < kickoff
            assert pick.locked_deadline is not None
            assert pick.created_at < pick.locked_deadline
    for snapshot in TeamScoreSnapshot.objects.select_related("game"):
        assert snapshot.game.start_date is not None
        assert snapshot.cutoff < snapshot.game.start_date
    bracket = Bracket.objects.get()
    assert bracket.cutoff < bracket.field.lock_at
    assert bracket.locked_at < bracket.field.lock_at


def test_the_demo_schedule_gives_every_team_games_and_box_scores(seeded: None) -> None:
    """The thin sample gets a schedule where each FBS or FCS team plays weekly."""
    games = Game.objects.filter(completed=True)
    assert games.count() >= 90
    # Only box scores and the synthetic efficiency counts (seed_game_efficiency).
    assert (
        not TeamGameStat.objects.filter(game__in=games)
        .exclude(stat_definition__key__in=(*BOX_SCORE_KEYS, *EFFICIENCY_KEYS))
        .exists()
    )
    # Every finished game has a box score for both teams, and the new ones a line.
    assert games.exclude(team_stats__isnull=False).count() == 0
    demo = Game.objects.filter(cfbd_id__gte=ID_BASE)
    assert demo.count() >= 80
    lined = set(BettingLine.objects.values_list("game_id", flat=True))
    assert {g.pk for g in demo} <= lined
    teams = {g.home_team_season_id for g in demo} | {
        g.away_team_season_id for g in demo
    }
    assert len(teams) >= 16


def test_models_make_real_picks_that_are_graded_right_and_wrong(seeded: None) -> None:
    """Scoring from box scores gives picks, some correct and some not."""
    main = PredictiveModel.objects.get(slug="ground-game-rater-v1")
    picks = Pick.objects.filter(model=main, status="pick")
    assert picks.count() >= 50
    graded = GradeResult.objects.filter(pick__model=main)
    assert graded.filter(su_correct=True).exists()
    assert graded.filter(su_correct=False).exists()


def test_forum_has_threads_an_edit_a_lock_links_and_a_report(seeded: None) -> None:
    """The forum covers the states staff and members look for."""
    assert Category.objects.filter(access=CategoryAccess.STAFF_ONLY).exists()
    assert Category.objects.filter(slug="announcements").exists()
    assert Thread.objects.count() >= 6
    assert Post.objects.filter(edited_at__isnull=False).exists()
    assert PostRevision.objects.exists()
    assert Thread.objects.filter(is_locked=True).exists()
    linked = Thread.objects.filter(game__isnull=False, team__isnull=False)
    assert linked.exists()
    assert Thread.objects.filter(ranking__isnull=False).exists()
    assert PostReport.objects.filter(resolved_at__isnull=True).exists()


def test_model_comments_have_a_reply_and_a_report(seeded: None) -> None:
    """Comments come from several members, one is a reply, one is reported."""
    comments = ModelComment.objects.all()
    assert comments.values("author").distinct().count() >= 3
    assert comments.filter(parent__isnull=False).exists()
    assert ModelCommentReport.objects.exists()


def test_members_have_pins_and_saved_views(seeded: None) -> None:
    """Pins and saved leaderboard views exist for the home page and menu."""
    assert Favorite.objects.filter(team__isnull=False).exists()
    assert Favorite.objects.filter(model__isnull=False).exists()
    assert SavedLeaderboardView.objects.exists()


def test_the_seed_refuses_outside_dev_and_test_settings(
    seeded: None, settings: Settings
) -> None:
    """Production settings are refused, the same guard as seed_dev_data."""
    settings.SETTINGS_MODULE = "config.settings.prod"
    with pytest.raises(CommandError, match="Refusing to seed"):
        call_command("seed_dev_community", stdout=StringIO())
    assert "config.settings.test" in seed_dev_data.ALLOWED_SETTINGS


def test_demo_pages_open_for_a_demo_member(
    recorded_manifest: None, seeded: None
) -> None:
    """A demo member can open the gallery, a model, brackets and the forum."""
    client = Client()
    assert client.login(username="demo-ava", password=DEMO_LOGIN_PHRASE)
    model = PredictiveModel.objects.get(slug="ground-game-rater-v1")
    thread = Thread.objects.first()
    assert thread is not None
    urls = [
        reverse("rankings:index"),
        reverse("predictions:model", args=[model.slug]),
        reverse("predictions:game-log", args=[model.slug]),
        reverse("predictions:brackets"),
        reverse("forum:index"),
        reverse("forum:thread", args=[thread.slug]),
    ]
    for url in urls:
        assert client.get(url).status_code == 200, url
