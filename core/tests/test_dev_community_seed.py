"""Tests for the demo community seed (users, rankings, models, forum, comments)."""

from collections import Counter
from io import StringIO

import pytest
from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.models import User
from core.models import Favorite
from core.services.dev_community.demo_schedule import (
    BOX_SCORE_KEYS,
    ID_BASE,
)
from core.services.dev_community.demo_season import (
    NoDemoSeasonError,
    pick_season,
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
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace logo downloads (a network call) with a no-op."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


@pytest.fixture(autouse=True)
def dev_settings(settings: Settings) -> None:
    """Make the seed guard see the test settings module."""
    settings.SETTINGS_MODULE = "config.settings.test"


@pytest.fixture
def seeded(settings: Settings) -> None:
    """Seed the recorded sample and the community on top of it."""
    # Set after any other settings override, which would otherwise hide it.
    settings.SETTINGS_MODULE = "config.settings.test"
    call_command("seed_dev_data", stdout=StringIO())


def _row_counts() -> dict[str, int]:
    """Return the number of rows of every model, by label."""
    return {
        model._meta.label: model.objects.count()
        for model in apps.get_models()
        if model._meta.managed and not model._meta.proxy
    }


def test_seed_dev_data_adds_the_community_unless_opted_out() -> None:
    """The default run makes demo users; --no-community leaves them out."""
    call_command("seed_dev_data", "--no-community", stdout=StringIO())
    assert not User.objects.filter(username="demo-ava").exists()
    out = StringIO()
    call_command("seed_dev_community", stdout=out)
    assert User.objects.filter(username="demo-ava").exists()
    assert "No CFBD calls made" in out.getvalue()


def test_running_the_seed_twice_changes_nothing(seeded: None) -> None:
    """A second run finds every row by its stable key and adds none."""
    first = _row_counts()
    call_command("seed_dev_community", stdout=StringIO())
    assert _row_counts() == first


def test_the_seed_makes_no_cfbd_calls(seeded: None) -> None:
    """The community seed reads the warehouse only."""
    assert apps.get_model("stats", "ApiCallLog").objects.count() == 0


def test_the_community_command_needs_warehouse_data() -> None:
    """With no finished games the command stops and says to seed first."""
    with pytest.raises(CommandError, match="seed_dev_data"):
        call_command("seed_dev_community", stdout=StringIO())
    with pytest.raises(NoDemoSeasonError):
        pick_season()


def test_the_seed_refuses_outside_dev_and_test_settings(
    seeded: None, settings: Settings
) -> None:
    """Production settings are refused, the same guard as seed_dev_data."""
    settings.SETTINGS_MODULE = "config.settings.prod"
    with pytest.raises(CommandError, match="Refusing to seed"):
        call_command("seed_dev_community", stdout=StringIO())
    assert "config.settings.test" in seed_dev_data.ALLOWED_SETTINGS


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
    assert (
        not TeamGameStat.objects.filter(game__in=games)
        .exclude(stat_definition__key__in=BOX_SCORE_KEYS)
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


def test_the_demo_schedule_is_skipped_for_a_full_season(settings: Settings) -> None:
    """A season that already has many finished games gets no demo games."""
    settings.SETTINGS_MODULE = "config.settings.test"
    call_command("seed_dev_data", "--no-community", stdout=StringIO())
    season = pick_season()
    GameFactory.create_batch(
        45, season_id=season.year, completed=True, home_points=3, away_points=1
    )
    call_command("seed_dev_community", stdout=StringIO())
    assert not Game.objects.filter(cfbd_id__gte=ID_BASE).exists()


def test_demo_games_can_be_switched_off(settings: Settings) -> None:
    """--no-demo-games builds the community on the sample as it is."""
    settings.SETTINGS_MODULE = "config.settings.test"
    call_command("seed_dev_data", "--no-demo-games", stdout=StringIO())
    assert User.objects.filter(username="demo-ava").exists()
    assert not Game.objects.filter(cfbd_id__gte=ID_BASE).exists()
    assert Game.objects.count() == 9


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
