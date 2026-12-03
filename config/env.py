"""Typed access to environment variables.

Every setting that comes from the environment is read through an ``Env`` instance.
Each read registers the variable once, with its type, default and description, so
the registry doubles as the source for the generated configuration reference.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from os import environ as os_environ
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

_TRUE_VALUES: frozenset[str] = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES: frozenset[str] = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvVar:
    """One registered environment variable and how it is documented."""

    name: str
    type_name: str
    default: object
    description: str
    required_in_prod: bool
    secret: bool


def parse_str(raw: str) -> str:
    """Return ``raw`` with surrounding whitespace removed."""
    return raw.strip()


def parse_bool(raw: str) -> bool:
    """Parse a boolean such as ``true``, ``0``, ``yes`` or ``off``.

    Raises:
        ValueError: If ``raw`` is not a recognised boolean word.
    """
    value = raw.strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    allowed = ", ".join(sorted(_TRUE_VALUES | _FALSE_VALUES))
    raise ValueError(f"expected one of {allowed}")


def parse_int(raw: str) -> int:
    """Parse a base-10 integer.

    Raises:
        ValueError: If ``raw`` is not an integer.
    """
    try:
        return int(raw.strip(), 10)
    except ValueError:
        raise ValueError("expected an integer") from None


def parse_list(raw: str) -> list[str]:
    """Split a comma-separated value into stripped, non-empty items."""
    return [item.strip() for item in raw.split(",") if item.strip()]


def parse_url(raw: str, schemes: Collection[str] | None = None) -> str:
    """Validate that ``raw`` is an absolute URL and return it stripped.

    Args:
        raw: The value to validate.
        schemes: If given, the URL scheme must be one of these.

    Raises:
        ValueError: If ``raw`` has no scheme or host, or a disallowed scheme.
    """
    value = raw.strip()
    try:
        parts = urlsplit(value)
        # Accessing ``port`` validates it; urlsplit alone does not.
        _ = parts.port
    except ValueError:
        raise ValueError("expected a valid URL") from None
    if not parts.scheme or parts.hostname is None or not parts.hostname:
        raise ValueError("expected an absolute URL with a scheme and host")
    if schemes is not None and parts.scheme not in schemes:
        allowed = ", ".join(sorted(schemes))
        raise ValueError(f"expected a URL with scheme {allowed}")
    return value


class Env:
    """Reads typed values from an environment mapping and records each variable."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        """Create a reader over ``environ``, which defaults to ``os.environ``."""
        self._environ: Mapping[str, str] = os_environ if environ is None else environ
        self._registry: dict[str, EnvVar] = {}
        # Parsers of the variables read through ``get_override``, so that
        # ``override`` can read them again later without registering twice.
        self._override_parsers: dict[str, Callable[[str], object]] = {}

    @property
    def variables(self) -> tuple[EnvVar, ...]:
        """Every registered variable, in registration order."""
        return tuple(self._registry.values())

    def get_str(
        self,
        name: str,
        *,
        default: str,
        description: str,
        required_in_prod: bool = False,
        secret: bool = False,
    ) -> str:
        """Read and register a string variable."""
        return self._read(
            name,
            parse_str,
            type_name="str",
            default=default,
            description=description,
            required_in_prod=required_in_prod,
            secret=secret,
        )

    def get_bool(
        self,
        name: str,
        *,
        default: bool,
        description: str,
        required_in_prod: bool = False,
    ) -> bool:
        """Read and register a boolean variable."""
        return self._read(
            name,
            parse_bool,
            type_name="bool",
            default=default,
            description=description,
            required_in_prod=required_in_prod,
            secret=False,
        )

    def get_int(
        self,
        name: str,
        *,
        default: int,
        description: str,
        required_in_prod: bool = False,
    ) -> int:
        """Read and register an integer variable."""
        return self._read(
            name,
            parse_int,
            type_name="int",
            default=default,
            description=description,
            required_in_prod=required_in_prod,
            secret=False,
        )

    def get_list(
        self,
        name: str,
        *,
        default: Sequence[str],
        description: str,
        required_in_prod: bool = False,
    ) -> list[str]:
        """Read and register a comma-separated list variable."""
        return self._read(
            name,
            parse_list,
            type_name="list",
            default=list(default),
            description=description,
            required_in_prod=required_in_prod,
            secret=False,
        )

    def get_url(
        self,
        name: str,
        *,
        default: str,
        description: str,
        schemes: Collection[str] | None = None,
        required_in_prod: bool = False,
        secret: bool = False,
    ) -> str:
        """Read and register a URL variable, optionally limited to ``schemes``.

        The default is validated too, so a bad default fails at startup.
        """

        def parser(raw: str) -> str:
            """Validate ``raw`` against the allowed schemes."""
            return parse_url(raw, schemes)

        return self._read(
            name,
            parser,
            type_name="url",
            default=parser(default),
            description=description,
            required_in_prod=required_in_prod,
            secret=secret,
        )

    def get_override[T](
        self,
        name: str,
        parser: Callable[[str], T],
        *,
        type_name: str,
        description: str,
        secret: bool = False,
    ) -> T | None:
        """Read and register a variable that overrides a database-backed setting.

        There is no default here: ``None`` means the variable is unset, and the
        runtime settings (``core.services.runtime_settings``) then fall back to
        the database and to their own defaults. Read it again later with
        ``override``, because the value can change while the process runs.
        """
        self._override_parsers[name] = parser
        return self._read(
            name,
            parser,
            type_name=type_name,
            default=None,
            description=description,
            required_in_prod=False,
            secret=secret,
        )

    def override(self, name: str) -> object | None:
        """Read a ``get_override`` variable again, returning ``None`` when unset.

        Raises:
            KeyError: If ``name`` was never registered with ``get_override``.
            ImproperlyConfigured: If the current value cannot be parsed.
        """
        parser = self._override_parsers[name]
        raw = self._raw(name)
        if raw is None:
            return None
        try:
            return parser(raw)
        except ValueError as exc:
            raise ImproperlyConfigured(
                f"Environment variable {name} is invalid: {exc}"
            ) from None

    def secret_values(self) -> list[str]:
        """Return the set values of variables registered as secret.

        The logging redaction filter masks these wherever they appear.
        """
        return [
            raw
            for var in self._registry.values()
            if var.secret and (raw := self._raw(var.name)) is not None
        ]

    def missing_required(self) -> list[str]:
        """Return the names of prod-required variables that are unset or empty."""
        return [
            var.name
            for var in self._registry.values()
            if var.required_in_prod and self._raw(var.name) is None
        ]

    def check_required(self) -> None:
        """Refuse to continue when any prod-required variable is missing.

        Raises:
            ImproperlyConfigured: Naming every missing variable.
        """
        missing = self.missing_required()
        if missing:
            names = ", ".join(missing)
            raise ImproperlyConfigured(
                f"Missing required environment variables: {names}"
            )

    def _raw(self, name: str) -> str | None:
        """Return the raw value of ``name``, treating an empty value as unset."""
        value = self._environ.get(name)
        if value is None or not value.strip():
            return None
        return value

    def _read[T, D](
        self,
        name: str,
        parser: Callable[[str], T],
        *,
        type_name: str,
        default: D,
        description: str,
        required_in_prod: bool,
        secret: bool,
    ) -> T | D:
        """Register ``name`` and return its parsed value, or ``default`` if unset.

        Raises:
            ValueError: If ``name`` was already registered.
            ImproperlyConfigured: If the value cannot be parsed.
        """
        if name in self._registry:
            raise ValueError(f"Environment variable {name} is registered twice")
        self._registry[name] = EnvVar(
            name=name,
            type_name=type_name,
            default=default,
            description=description,
            required_in_prod=required_in_prod,
            secret=secret,
        )
        raw = self._raw(name)
        if raw is None:
            return default
        try:
            return parser(raw)
        except ValueError as exc:
            # Never echo a secret value back into logs or tracebacks.
            shown = "" if secret else f" (got {raw!r})"
            raise ImproperlyConfigured(
                f"Environment variable {name} is invalid: {exc}{shown}"
            ) from None


# The process-wide reader that every settings module uses.
env = Env()
