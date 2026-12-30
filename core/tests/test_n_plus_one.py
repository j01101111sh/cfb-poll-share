"""Tests for the N+1 checker and the django-zeal settings."""

import tomllib
from pathlib import Path

import pytest
from django.conf import settings
from zeal import NPlusOneError

from config.n_plus_one import SESSIONS, ZEAL, with_zeal_middleware
from core.services.task_n_plus_one import end_task_scope, start_task_scope
from core.tests.support import n_plus_one, n_plus_one_sample
from stats.tests.factories.team_season import TeamSeasonFactory

QUERY = "stats.TeamSeason.team"


@pytest.fixture
def sample_is_application(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat the sample module, which lives with the tests, as application code."""
    original = n_plus_one._is_application

    def is_application(filename: str) -> bool:
        """Count the sample module as application code too."""
        return filename == n_plus_one_sample.__file__ or original(filename)

    monkeypatch.setattr(n_plus_one, "_is_application", is_application)


@pytest.mark.django_db
@pytest.mark.usefixtures("sample_is_application")
def test_a_lazy_load_per_row_fails() -> None:
    """One call that loads a relation for each row raises."""
    TeamSeasonFactory.create_batch(2)
    with pytest.raises(NPlusOneError, match=QUERY):
        n_plus_one_sample.school_names()


@pytest.mark.django_db
@pytest.mark.usefixtures("sample_is_application")
def test_separate_calls_do_not_add_up() -> None:
    """Two calls that each load one relation are not an N+1."""
    TeamSeasonFactory.create()
    assert n_plus_one_sample.school_names() == n_plus_one_sample.school_names()


@pytest.mark.django_db
@pytest.mark.usefixtures("sample_is_application")
def test_an_allowed_repeat_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """An entry for the query and function lets the repeat through."""
    key = (QUERY, "core/tests/support/n_plus_one_sample.py::school_names")
    monkeypatch.setitem(n_plus_one.ALLOWED, key, "For this test.")
    TeamSeasonFactory.create_batch(2)
    assert len(n_plus_one_sample.school_names()) == 2


def test_zeal_middleware_sits_before_sessions() -> None:
    """Session and user loads fall inside the request's scope."""
    assert with_zeal_middleware(["a", SESSIONS, "b"]) == ["a", ZEAL, SESSIONS, "b"]
    assert settings.MIDDLEWARE.index(ZEAL) + 1 == settings.MIDDLEWARE.index(SESSIONS)


def test_a_task_scope_closes_only_what_it_opened() -> None:
    """Scopes nest, and finishing without a start changes nothing."""
    end_task_scope(object())
    start_task_scope(object())
    start_task_scope(object())
    end_task_scope(object())
    end_task_scope(object())
    end_task_scope(object())


def test_zeal_is_a_development_dependency_only() -> None:
    """The package is in ``devserver`` and is not a runtime dependency."""
    project = tomllib.loads(
        (Path(settings.BASE_DIR) / "pyproject.toml").read_text(encoding="utf-8")
    )
    groups = project["dependency-groups"]
    assert any(d.startswith("django-zeal") for d in groups["devserver"])
    assert not any("zeal" in d for d in project["project"]["dependencies"])
