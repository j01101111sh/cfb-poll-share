"""Tests that every project model has a factory_boy factory that builds valid rows."""

import importlib
import pkgutil
from types import ModuleType
from typing import Any

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Model
from factory.django import DjangoModelFactory

DOMAIN_APPS: tuple[str, ...] = ("core", "accounts", "stats", "rankings", "predictions")


def _import_factory_modules() -> list[ModuleType]:
    """Import each domain app's ``tests.factories`` package and its modules."""
    modules: list[ModuleType] = []
    for app_label in DOMAIN_APPS:
        package_name = f"{app_label}.tests.factories"
        try:
            package = importlib.import_module(package_name)
        except ModuleNotFoundError:
            continue
        modules.append(package)
        for info in pkgutil.iter_modules(package.__path__, f"{package_name}."):
            modules.append(importlib.import_module(info.name))
    return modules


def _all_subclasses(cls: type) -> list[type]:
    """Return every subclass of ``cls``, however deep."""
    found: list[type] = []
    for sub in cls.__subclasses__():
        found.append(sub)
        found.extend(_all_subclasses(sub))
    return found


def _project_factories() -> dict[type[Model], type[DjangoModelFactory[Any]]]:
    """Return the project's factories, keyed by the model each one builds."""
    _import_factory_modules()
    factories: dict[type[Model], type[DjangoModelFactory[Any]]] = {}
    for factory_class in _all_subclasses(DjangoModelFactory):
        if not factory_class.__module__.startswith(
            tuple(f"{label}." for label in DOMAIN_APPS)
        ):
            continue
        if not issubclass(factory_class, DjangoModelFactory):
            continue
        model: object = factory_class._meta.model
        if isinstance(model, type) and issubclass(model, Model):
            factories[model] = factory_class
    return factories


def _models_needing_factories() -> list[type[Model]]:
    """Return the user model plus every concrete model in the domain apps."""
    models: list[type[Model]] = [get_user_model()]
    for app_label in DOMAIN_APPS:
        models.extend(
            model
            for model in apps.get_app_config(app_label).get_models()
            if not model._meta.abstract and not model._meta.proxy
        )
    return models


def test_every_model_has_a_factory() -> None:
    """Each domain model, and the user model, has a factory in ``tests/factories``."""
    factories = _project_factories()
    missing = [
        model._meta.label
        for model in _models_needing_factories()
        if model not in factories
    ]
    assert missing == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "factory_class",
    sorted(_project_factories().values(), key=lambda cls: cls.__qualname__),
    ids=lambda cls: cls.__qualname__,
)
def test_factory_builds_a_valid_saved_row(
    factory_class: type[DjangoModelFactory[Any]],
) -> None:
    """Each factory saves a row that passes the model's own validation."""
    first = factory_class.create()
    second = factory_class.create()
    first.full_clean()
    second.full_clean()
    assert first.pk is not None
    assert first.pk != second.pk
