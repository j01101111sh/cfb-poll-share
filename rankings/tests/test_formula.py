"""Tests for the formula language: parsing, evaluating, errors and limits."""

import math

import pytest

from rankings.services.formula import (
    MAX_DEPTH,
    MAX_LENGTH,
    MAX_NODES,
    MAX_VARIABLES,
    FormulaError,
    evaluate,
    parse_formula,
)


def _value(text: str, **values: float | None) -> float | None:
    """Parse ``text`` and evaluate it with ``team.<name>`` set from ``values``."""
    formula = parse_formula(text)
    return evaluate(formula.root, {f"team.{k}": v for k, v in values.items()})


def test_arithmetic_follows_the_usual_precedence() -> None:
    """Multiplication binds tighter than addition and brackets override both."""
    assert _value("a + 2 * b", a=1, b=3) == 7
    assert _value("(a + 2) * b", a=1, b=3) == 9
    assert _value("a - b - 1", a=10, b=3) == 6
    assert _value("a / b * 2", a=12, b=3) == 8
    assert _value("-a + 5", a=2) == 3
    assert _value("--a", a=2) == 2
    assert _value("+a", a=2) == 2


def test_issue_example_formula() -> None:
    """The example from the issue evaluates as written."""
    value = _value("(pf - pa) / games + 0.5 * sos", pf=300, pa=200, games=10, sos=0.6)
    assert value == pytest.approx(10.3)


def test_functions() -> None:
    """Every function gives the expected value."""
    assert _value("abs(a)", a=-3) == 3
    assert _value("sqrt(a)", a=16) == 4
    assert _value("log(a)", a=math.e) == pytest.approx(1.0)
    assert _value("min(a, b, 2)", a=5, b=3) == 2
    assert _value("max(a, b)", a=5, b=3) == 5


def test_short_names_and_full_keys_are_the_same_stat() -> None:
    """A name without a dot means ``team.<name>``; the canonical form is equal."""
    short = parse_formula("points_per_game - 1")
    full = parse_formula("  team.points_per_game   -  1.0 ")
    assert short.variables == ("team.points_per_game",)
    assert short.canonical == full.canonical == "(team.points_per_game - 1.0)"


def test_variables_are_listed_once_in_order_of_use() -> None:
    """Repeated stats are listed once, first use first."""
    assert parse_formula("b + a * b + c").variables == ("team.b", "team.a", "team.c")


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("a / b", {"a": 1, "b": 0}),
        ("a / (b - b)", {"a": 1, "b": 4}),
        ("log(a)", {"a": 0}),
        ("log(a)", {"a": -1}),
        ("sqrt(a)", {"a": -1}),
        ("a + b", {"a": 1, "b": None}),
        ("min(a, b)", {"a": 1, "b": None}),
        ("a * b", {"a": 1e200, "b": 1e200}),
    ],
)
def test_values_with_no_answer_are_missing(
    text: str, values: dict[str, float | None]
) -> None:
    """A zero divisor, out-of-range log or sqrt, or a missing input gives None."""
    assert _value(text, **values) is None


def test_a_stat_missing_from_the_values_is_missing() -> None:
    """A key the caller did not supply counts as no value."""
    assert evaluate(parse_formula("a + 1").root, {}) is None


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("", "Enter a formula"),
        ("   ", "Enter a formula"),
        ("a +", "ends too soon"),
        ("(a + b", "Expected ')'"),
        ("a + b)", "Unexpected ')'"),
        ("a b", "Unexpected 'b'"),
        ("a $ b", "Unexpected character '$'"),
        ("a ** b", "Unexpected '*'"),
        ("a ^ b", "Unexpected character '^'"),
        ("sin(a)", "Unknown function 'sin'"),
        ("abs(a, b)", "abs() takes 1 argument"),
        ("min(a)", "min() takes 2 to 8 arguments"),
        ("abs()", "Unexpected ')'"),
        ("1 + 2", "Use at least one stat"),
        ("a.b.", "Unexpected character"),
    ],
)
def test_syntax_errors_say_what_and_where(text: str, fragment: str) -> None:
    """Bad syntax raises a FormulaError whose message names the problem."""
    with pytest.raises(FormulaError) as caught:
        parse_formula(text)
    assert fragment in str(caught.value)


def test_error_position_is_one_based_in_the_message() -> None:
    """The message points at the offending character."""
    with pytest.raises(FormulaError) as caught:
        parse_formula("a + $")
    assert caught.value.position == 4
    assert str(caught.value).endswith("(character 5)")


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os').system('true')",
        "open('/etc/passwd')",
        "a if b else c",
        "[a for a in b]",
        "lambda: a",
        "exec(a)",
    ],
)
def test_python_is_never_evaluated(text: str) -> None:
    """Code-shaped text is rejected by the parser, not run."""
    with pytest.raises(FormulaError):
        parse_formula(text)


def test_length_limit() -> None:
    """A formula over the length limit is rejected before parsing."""
    with pytest.raises(FormulaError, match="too long"):
        parse_formula("a + " * (MAX_LENGTH // 4) + "a")


def test_node_limit() -> None:
    """A formula with too many parts is rejected."""
    text = " + ".join(["a"] * (MAX_NODES // 2 + 1))
    assert len(text) < MAX_LENGTH
    with pytest.raises(FormulaError, match="too complex"):
        parse_formula(text)


def test_depth_limit() -> None:
    """Deeply nested brackets are rejected rather than recursed into."""
    text = "(" * (MAX_DEPTH + 1) + "a" + ")" * (MAX_DEPTH + 1)
    with pytest.raises(FormulaError, match="nested"):
        parse_formula(text)
    sign_text = "-" * (MAX_DEPTH + 1) + "a"
    with pytest.raises(FormulaError, match="nested"):
        parse_formula(sign_text)


def test_variable_limit() -> None:
    """A formula may read only so many different stats."""
    text = " + ".join(f"s{n}" for n in range(MAX_VARIABLES + 1))
    with pytest.raises(FormulaError, match="at most"):
        parse_formula(text)


def test_brackets_at_the_depth_limit_are_allowed() -> None:
    """Nesting up to the limit still parses."""
    text = "(" * (MAX_DEPTH - 1) + "a" + ")" * (MAX_DEPTH - 1)
    assert parse_formula(text).variables == ("team.a",)


def test_dotted_names_are_only_ever_stat_keys() -> None:
    """``a.__class__`` is a (nonexistent) stat key, never attribute access."""
    formula = parse_formula("a.__class__")
    assert formula.variables == ("a.__class__",)
    assert evaluate(formula.root, {}) is None


def test_long_hostile_input_is_rejected_quickly() -> None:
    """Pathological digit and dot runs hit the length limit or a syntax error fast."""
    for text in ("9" * MAX_LENGTH + "9", "A." * 250 + "!", "9" * 400 + "!"):
        with pytest.raises(FormulaError):
            parse_formula(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [(".5 + a", 0.5 + 2), ("5. + a", 7), ("1.5*a", 3), ("a.b + 1", None)],
)
def test_number_and_name_scanning(text: str, expected: float | None) -> None:
    """Leading and trailing dots in numbers read as numbers; dotted names are one stat."""
    formula = parse_formula(text)
    assert evaluate(formula.root, {"team.a": 2.0}) == expected


def test_a_trailing_dot_after_a_name_is_rejected() -> None:
    """``a.`` is not a name followed by a dot."""
    with pytest.raises(FormulaError, match=r"Unexpected character '\.'"):
        parse_formula("a. + 1")
