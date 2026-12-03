"""Tests for ``config.env.Env``: reading, registering and prod checks."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import Env, EnvVar


def test_unset_variable_returns_default() -> None:
    """An unset variable falls back to its default."""
    reader = Env({})
    assert reader.get_str("NAME", default="fallback", description="d") == "fallback"


def test_empty_variable_counts_as_unset() -> None:
    """An empty or blank value falls back to the default, like an unset one."""
    reader = Env({"NAME": "  "})
    assert reader.get_int("NAME", default=5, description="d") == 5


def test_each_type_reads_from_environment() -> None:
    """Every typed getter parses the value from the environment mapping."""
    reader = Env(
        {
            "S": "text",
            "B": "yes",
            "I": "12",
            "L": "a,b",
            "U": "https://example.com",
        }
    )
    assert reader.get_str("S", default="", description="d") == "text"
    assert reader.get_bool("B", default=False, description="d") is True
    assert reader.get_int("I", default=0, description="d") == 12
    assert reader.get_list("L", default=[], description="d") == ["a", "b"]
    assert reader.get_url("U", default="http://x", description="d") == (
        "https://example.com"
    )


def test_registry_records_type_default_and_description() -> None:
    """Each read registers the variable with its metadata, in order."""
    reader = Env({})
    reader.get_bool("FLAG", default=True, description="A flag.")
    reader.get_list(
        "ITEMS", default=("a",), description="Items.", required_in_prod=True
    )
    assert reader.variables == (
        EnvVar(
            name="FLAG",
            type_name="bool",
            default=True,
            description="A flag.",
            required_in_prod=False,
            secret=False,
        ),
        EnvVar(
            name="ITEMS",
            type_name="list",
            default=["a"],
            description="Items.",
            required_in_prod=True,
            secret=False,
        ),
    )


def test_registering_twice_is_an_error() -> None:
    """A variable can be registered only once."""
    reader = Env({})
    reader.get_str("NAME", default="", description="d")
    with pytest.raises(ValueError, match="NAME is registered twice"):
        reader.get_str("NAME", default="", description="d")


def test_malformed_value_names_variable_and_value() -> None:
    """A parse failure names the variable and shows a non-secret value."""
    reader = Env({"PORT": "eighty"})
    with pytest.raises(ImproperlyConfigured, match=r"PORT is invalid.*'eighty'"):
        reader.get_int("PORT", default=80, description="d")


def test_malformed_secret_value_is_not_shown() -> None:
    """A parse failure on a secret variable never includes the value."""
    reader = Env({"DB": "hunter2-not-a-url"})
    with pytest.raises(ImproperlyConfigured) as excinfo:
        reader.get_url("DB", default="postgres://h/d", description="d", secret=True)
    assert "DB is invalid" in str(excinfo.value)
    assert "hunter2" not in str(excinfo.value)


def test_url_scheme_is_enforced() -> None:
    """A URL with a scheme outside ``schemes`` is rejected."""
    reader = Env({"CACHE": "http://localhost"})
    with pytest.raises(ImproperlyConfigured, match="CACHE is invalid"):
        reader.get_url(
            "CACHE", default="redis://localhost", description="d", schemes={"redis"}
        )


def test_bad_url_default_fails_fast() -> None:
    """An invalid default URL is caught at startup, not when first used."""
    reader = Env({})
    with pytest.raises(ValueError, match="expected a URL with scheme redis"):
        reader.get_url("CACHE", default="http://x", description="d", schemes={"redis"})


def test_check_required_names_every_missing_variable() -> None:
    """The prod check lists each required variable that is unset or empty."""
    reader = Env({"PRESENT": "x", "EMPTY": ""})
    for name in ("PRESENT", "EMPTY", "ABSENT"):
        reader.get_str(name, default="dev", description="d", required_in_prod=True)
    reader.get_str("OPTIONAL", default="dev", description="d")
    assert reader.missing_required() == ["EMPTY", "ABSENT"]
    with pytest.raises(
        ImproperlyConfigured,
        match="Missing required environment variables: EMPTY, ABSENT",
    ):
        reader.check_required()


def test_check_required_passes_when_all_set() -> None:
    """The prod check is silent when every required variable is set."""
    reader = Env({"KEY": "value"})
    reader.get_str("KEY", default="", description="d", required_in_prod=True)
    reader.check_required()
