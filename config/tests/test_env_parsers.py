"""Tests for the value parsers in ``config.env``."""

import pytest

from config.env import parse_bool, parse_int, parse_list, parse_str, parse_url


def test_parse_str_strips_whitespace() -> None:
    """Surrounding whitespace is removed from strings."""
    assert parse_str("  hello world \n") == "hello world"


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "Yes", "on", " true "])
def test_parse_bool_true_values(raw: str) -> None:
    """Common truthy words parse to ``True`` regardless of case and spacing."""
    assert parse_bool(raw) is True


@pytest.mark.parametrize("raw", ["0", "false", "False", "no", "OFF"])
def test_parse_bool_false_values(raw: str) -> None:
    """Common falsy words parse to ``False``."""
    assert parse_bool(raw) is False


@pytest.mark.parametrize("raw", ["maybe", "2", "t", "y", "truthy"])
def test_parse_bool_rejects_malformed(raw: str) -> None:
    """Anything that is not a recognised boolean word is rejected."""
    with pytest.raises(ValueError, match="expected one of"):
        parse_bool(raw)


@pytest.mark.parametrize(("raw", "expected"), [("0", 0), ("42", 42), (" -7 ", -7)])
def test_parse_int_valid(raw: str, expected: int) -> None:
    """Base-10 integers parse, including negatives and padded values."""
    assert parse_int(raw) == expected


@pytest.mark.parametrize("raw", ["1.5", "ten", "0x10", "1e3", "--1"])
def test_parse_int_rejects_malformed(raw: str) -> None:
    """Floats, words and non-decimal literals are rejected."""
    with pytest.raises(ValueError, match="expected an integer"):
        parse_int(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a,b,c", ["a", "b", "c"]),
        (" a , b ", ["a", "b"]),
        ("a,,b,", ["a", "b"]),
        ("single", ["single"]),
        (" , ", []),
    ],
)
def test_parse_list(raw: str, expected: list[str]) -> None:
    """Lists split on commas and drop blank items."""
    assert parse_list(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "https://example.com",
        "redis://localhost:6379/0",
        "postgres://user:pa%40ss@db:5432/name",
    ],
)
def test_parse_url_valid(raw: str) -> None:
    """Absolute URLs with a scheme and host are accepted unchanged."""
    assert parse_url(f" {raw} ") == raw


@pytest.mark.parametrize(
    "raw",
    [
        "localhost:6379",
        "/just/a/path",
        "not a url",
        "http://",
        "redis://host:notaport/0",
    ],
)
def test_parse_url_rejects_malformed(raw: str) -> None:
    """Relative URLs, missing hosts and bad ports are rejected."""
    with pytest.raises(ValueError, match="expected"):
        parse_url(raw)


def test_parse_url_enforces_schemes() -> None:
    """A URL outside the allowed schemes is rejected and the schemes are named."""
    with pytest.raises(ValueError, match="redis, rediss"):
        parse_url("http://localhost", {"redis", "rediss"})


def test_parse_url_accepts_allowed_scheme() -> None:
    """A URL inside the allowed schemes is accepted."""
    assert parse_url("rediss://cache:6380/1", {"redis", "rediss"}) == (
        "rediss://cache:6380/1"
    )
