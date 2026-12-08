"""A small algebraic formula language over stat keys.

Pure: no ORM, no settings. ``parse_formula`` turns text such as
``(team.points_per_game - team.points_allowed_per_game) + 0.5 * team.strength_of_schedule``
into an expression tree, and ``evaluate`` computes it for one team's values.
Nothing is ever passed to ``eval``; the parser accepts only the grammar below
and rejects anything else with a ``FormulaError`` that says where.

Grammar (usual precedence, left to right)::

    expr    = term (("+" | "-") term)*
    term    = unary (("*" | "/") unary)*
    unary   = ("-" | "+") unary | atom
    atom    = NUMBER | NAME | NAME "(" expr ("," expr)* ")" | "(" expr ")"

Names are stat keys (``team.points_per_game``). A name with no dot is short for
``team.<name>``, so ``points_per_game`` works too. The functions are ``abs``,
``sqrt`` and ``log`` (natural log) with one argument, and ``min`` and ``max``
with two to ``MAX_ARGUMENTS``.

A value is *missing* (``None``) when a stat it reads is missing, a divisor is
zero, ``log`` gets a number that is not above zero, ``sqrt`` gets a negative
number, or the result is not a finite number. Missing spreads: any operation
with a missing input is missing, so the caller decides what a missing score
means (the ranking's missing-value setting). Evaluating is plain Python over
values the caller already queried, so a formula adds no queries.

Limits keep a formula cheap to run and to read: ``MAX_LENGTH`` characters,
``MAX_NODES`` nodes, ``MAX_DEPTH`` levels of nesting and ``MAX_VARIABLES``
different stats.
"""

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import override

logger = logging.getLogger(__name__)

MAX_LENGTH = 500
MAX_NODES = 100
MAX_DEPTH = 20
MAX_VARIABLES = 15
MAX_ARGUMENTS = 8

# The prefix a bare name gets, so ``points_per_game`` means ``team.points_per_game``.
DEFAULT_PREFIX = "team."

_OPERATORS = frozenset("-+*/(),")
_DIGITS = frozenset("0123456789")
_NAME_START = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")
_NAME_PART = _NAME_START | _DIGITS


# name -> (fewest arguments, most arguments)
FUNCTION_ARITY: dict[str, tuple[int, int]] = {
    "abs": (1, 1),
    "sqrt": (1, 1),
    "log": (1, 1),
    "min": (2, MAX_ARGUMENTS),
    "max": (2, MAX_ARGUMENTS),
}


class FormulaError(ValueError):
    """The formula cannot be read or used; the message says why, for the member.

    ``position`` is the 0-based character the problem starts at, when known.
    """

    def __init__(self, message: str, position: int | None = None) -> None:
        """Remember the message and where in the text it applies."""
        super().__init__(message)
        self.message = message
        self.position = position

    @override
    def __str__(self) -> str:
        """Return the message, with the 1-based character it refers to."""
        if self.position is None:
            return self.message
        return f"{self.message} (character {self.position + 1})"


@dataclass(frozen=True, slots=True)
class Number:
    """A numeric constant."""

    value: float


@dataclass(frozen=True, slots=True)
class Variable:
    """A stat, by full key."""

    key: str


@dataclass(frozen=True, slots=True)
class Negate:
    """The negative of an expression."""

    operand: Expr


@dataclass(frozen=True, slots=True)
class Binary:
    """Two expressions joined by ``+``, ``-``, ``*`` or ``/``."""

    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Call:
    """A function applied to arguments."""

    function: str
    args: tuple[Expr, ...]


type Expr = Number | Variable | Negate | Binary | Call


@dataclass(frozen=True, slots=True)
class Formula:
    """A parsed formula.

    ``canonical`` is the tree written out in one fixed form (full stat keys,
    explicit brackets, one spelling per number), so two formulas that differ
    only in spacing, short names or ``1`` versus ``1.0`` are equal. It is what
    the ranking's hash and a model's frozen recipe store. ``variables`` are the
    distinct stat keys in order of first use.
    """

    root: Expr
    canonical: str
    variables: tuple[str, ...]
    node_count: int


@dataclass(frozen=True, slots=True)
class _Token:
    """One piece of the text: its kind, text and starting character."""

    kind: str
    text: str
    position: int


def _scan_number(text: str, start: int) -> int:
    """Return where the number starting at ``start`` ends: digits, then an optional ``.digits``."""
    end = start
    while end < len(text) and text[end] in _DIGITS:
        end += 1
    if end < len(text) and text[end] == ".":
        end += 1
        while end < len(text) and text[end] in _DIGITS:
            end += 1
    return end


def _scan_name(text: str, start: int) -> int:
    """Return where the dotted name starting at ``start`` ends.

    A name is parts of letters, digits and underscores (not starting with a
    digit) joined by single dots. A dot not followed by a part is not consumed,
    so ``a.`` leaves the dot to be rejected as an unexpected character.
    """
    end = start
    while True:
        end += 1
        while end < len(text) and text[end] in _NAME_PART:
            end += 1
        if end + 1 < len(text) and text[end] == "." and text[end + 1] in _NAME_START:
            end += 1
            continue
        return end


def _tokenize(text: str) -> list[_Token]:
    """Split ``text`` into tokens, rejecting any character the grammar lacks.

    A single left-to-right scan with no regular expression, so the time taken
    is linear in the length whatever the input.
    """
    tokens: list[_Token] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char in _DIGITS or (char == "." and text[index + 1 : index + 2] in _DIGITS):
            end = _scan_number(text, index)
            kind = "number"
        elif char in _NAME_START:
            end = _scan_name(text, index)
            kind = "name"
        elif char in _OPERATORS:
            end = index + 1
            kind = "op"
        else:
            raise FormulaError(f"Unexpected character {char!r}", index)
        tokens.append(_Token(kind, text[index:end], index))
        index = end
    return tokens


class _Parser:
    """Recursive-descent parser; one instance reads one formula."""

    def __init__(self, tokens: list[_Token], length: int) -> None:
        """Start at the first token; ``length`` is where end-of-text errors point."""
        self._tokens = tokens
        self._length = length
        self._index = 0
        self._depth = 0
        self.nodes = 0

    def _peek(self) -> _Token | None:
        """Return the next token without consuming it."""
        return self._tokens[self._index] if self._index < len(self._tokens) else None

    def _take(self) -> _Token:
        """Consume and return the next token."""
        token = self._peek()
        if token is None:
            raise FormulaError("The formula ends too soon", self._length)
        self._index += 1
        return token

    def _is_op(self, *ops: str) -> bool:
        """Return True if the next token is one of the operators ``ops``."""
        token = self._peek()
        return token is not None and token.kind == "op" and token.text in ops

    def _expect(self, op: str) -> None:
        """Consume the operator ``op`` or raise."""
        token = self._peek()
        if token is None or token.kind != "op" or token.text != op:
            where = self._length if token is None else token.position
            found = "the end" if token is None else repr(token.text)
            raise FormulaError(f"Expected {op!r} but found {found}", where)
        self._index += 1

    def _count(self, position: int) -> None:
        """Count a node, failing once the formula is too big."""
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise FormulaError(
                f"The formula is too complex: use at most {MAX_NODES} numbers, "
                "stats, operators and functions",
                position,
            )

    def parse(self) -> Expr:
        """Read the whole formula; anything left over is an error."""
        if not self._tokens:
            raise FormulaError("Enter a formula")
        expr = self._expr()
        leftover = self._peek()
        if leftover is not None:
            raise FormulaError(f"Unexpected {leftover.text!r}", leftover.position)
        return expr

    def _expr(self) -> Expr:
        """Read terms joined by ``+`` and ``-``."""
        self._depth += 1
        upcoming = self._peek()
        position = self._length if upcoming is None else upcoming.position
        if self._depth > MAX_DEPTH:
            raise FormulaError(
                f"Too many nested brackets or functions (at most {MAX_DEPTH})",
                position,
            )
        left = self._term()
        while self._is_op("+", "-"):
            op = self._take()
            self._count(op.position)
            left = Binary(op.text, left, self._term())
        self._depth -= 1
        return left

    def _term(self) -> Expr:
        """Read factors joined by ``*`` and ``/``."""
        left = self._unary()
        while self._is_op("*", "/"):
            op = self._take()
            self._count(op.position)
            left = Binary(op.text, left, self._unary())
        return left

    def _unary(self) -> Expr:
        """Read an optional sign followed by an atom."""
        if self._is_op("-", "+"):
            sign = self._take()
            self._depth += 1
            if self._depth > MAX_DEPTH:
                raise FormulaError(
                    f"Too many nested signs (at most {MAX_DEPTH})", sign.position
                )
            operand = self._unary()
            self._depth -= 1
            if sign.text == "+":
                return operand
            self._count(sign.position)
            return Negate(operand)
        return self._atom()

    def _atom(self) -> Expr:
        """Read a number, a stat, a function call or a bracketed expression."""
        token = self._take()
        if token.kind == "number":
            self._count(token.position)
            return Number(float(token.text))
        if token.kind == "name":
            if self._is_op("("):
                return self._call(token)
            self._count(token.position)
            return Variable(canonical_key(token.text))
        if token.kind == "op" and token.text == "(":
            inner = self._expr()
            self._expect(")")
            return inner
        raise FormulaError(f"Unexpected {token.text!r}", token.position)

    def _call(self, name: _Token) -> Expr:
        """Read ``name(arg, ...)`` once ``name`` has been consumed."""
        arity = FUNCTION_ARITY.get(name.text)
        if arity is None:
            known = ", ".join(sorted(FUNCTION_ARITY))
            raise FormulaError(
                f"Unknown function {name.text!r}; the functions are {known}",
                name.position,
            )
        self._count(name.position)
        self._expect("(")
        args = [self._expr()]
        while self._is_op(","):
            self._take()
            args.append(self._expr())
        self._expect(")")
        low, high = arity
        if not low <= len(args) <= high:
            wanted = f"{low}" if low == high else f"{low} to {high}"
            raise FormulaError(
                f"{name.text}() takes {wanted} argument{'s' if high != 1 else ''}, "
                f"not {len(args)}",
                name.position,
            )
        return Call(name.text, tuple(args))


def canonical_key(name: str) -> str:
    """Return the full stat key for a name written in a formula."""
    return name if "." in name else f"{DEFAULT_PREFIX}{name}"


def _canonical(expr: Expr) -> str:
    """Write ``expr`` in the one fixed form described on ``Formula``."""
    match expr:
        case Number(value):
            return repr(value)
        case Variable(key):
            return key
        case Negate(operand):
            return f"(-{_canonical(operand)})"
        case Binary(op, left, right):
            return f"({_canonical(left)} {op} {_canonical(right)})"
        case Call(function, args):
            return f"{function}({', '.join(_canonical(a) for a in args)})"


def _variables(expr: Expr, found: dict[str, None]) -> None:
    """Collect the stat keys in ``expr`` into ``found``, in order of first use."""
    match expr:
        case Number():
            pass
        case Variable(key):
            found.setdefault(key)
        case Negate(operand):
            _variables(operand, found)
        case Binary(_, left, right):
            _variables(left, found)
            _variables(right, found)
        case Call(_, args):
            for arg in args:
                _variables(arg, found)


def parse_formula(text: str) -> Formula:
    """Parse ``text`` into a ``Formula``, or raise ``FormulaError``.

    Only the syntax and the limits are checked here. Whether each stat exists
    is the caller's check (``Formula.variables`` lists them).
    """
    if len(text) > MAX_LENGTH:
        raise FormulaError(
            f"The formula is too long: use at most {MAX_LENGTH} characters"
        )
    parser = _Parser(_tokenize(text), len(text))
    root = parser.parse()
    found: dict[str, None] = {}
    _variables(root, found)
    if len(found) > MAX_VARIABLES:
        raise FormulaError(f"Use at most {MAX_VARIABLES} different stats")
    if not found:
        raise FormulaError(
            "Use at least one stat; a formula of only numbers ranks nothing"
        )
    return Formula(root, _canonical(root), tuple(found), parser.nodes)


def _finite(value: float) -> float | None:
    """Return ``value`` unless it is infinite or not a number."""
    return value if math.isfinite(value) else None


_FUNCTIONS: dict[str, Callable[..., float | None]] = {
    "abs": abs,
    "sqrt": lambda x: math.sqrt(x) if x >= 0 else None,
    "log": lambda x: math.log(x) if x > 0 else None,
    "min": min,
    "max": max,
}


def evaluate(expr: Expr, values: Mapping[str, float | None]) -> float | None:
    """Evaluate ``expr`` with ``values`` by stat key; None when the result is missing."""
    try:
        return _evaluate(expr, values)
    except OverflowError:
        # A float operation overflowed (for example a huge product): not a number.
        return None


def _evaluate(expr: Expr, values: Mapping[str, float | None]) -> float | None:
    """Do the work of ``evaluate``, letting float overflow escape to it."""
    match expr:
        case Number(value):
            return value
        case Variable(key):
            return values.get(key)
        case Negate(operand):
            inner = _evaluate(operand, values)
            return None if inner is None else -inner
        case Binary(op, left, right):
            a, b = _evaluate(left, values), _evaluate(right, values)
            if a is None or b is None:
                return None
            match op:
                case "+":
                    return _finite(a + b)
                case "-":
                    return _finite(a - b)
                case "*":
                    return _finite(a * b)
                case _:
                    return None if b == 0 else _finite(a / b)
        case Call(function, args):
            inputs = [_evaluate(arg, values) for arg in args]
            if any(item is None for item in inputs):
                return None
            result = _FUNCTIONS[function](*inputs)
            return None if result is None else _finite(result)
