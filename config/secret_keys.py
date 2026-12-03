"""Generate secret keys on first run and keep them in the data directory.

A self-hosted install should start without the host choosing a ``SECRET_KEY``.
When a key's environment variable is unset, the container entrypoint's
pre-setup hook (``ensure_secret_keys``) generates the key once, writes it to
``DATA_DIR`` with mode 0600 and exports it for the settings and the role. Later
starts, and image upgrades that keep the volume, read the same file back.

Processes that do not start through the entrypoint, such as
``docker compose exec web python manage.py shell``, inherit the container's
original environment rather than the entrypoint's. The settings call
``load_persisted_keys`` so they find the saved keys too. That function only
reads; generating is left to the entrypoint.

An environment variable always wins: when it is set, its file is neither read
nor written. Key values are never logged.
"""

import base64
import logging
import os
import secrets
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.env import Env

logger = logging.getLogger(__name__)

# Where the container's data volume is mounted. The settings register
# DATA_DIR with this default, so the two cannot drift apart.
DEFAULT_DATA_DIR = "/data"
DATA_DIR_DESCRIPTION = (
    "Directory for data the app writes itself, such as generated secret keys. "
    "Mount a persistent volume here."
)

KEY_FILE_MODE = 0o600


def generate_secret_key() -> str:
    """Return a new Django ``SECRET_KEY``: 50 random bytes, URL-safe base64."""
    return secrets.token_urlsafe(50)


def generate_field_encryption_key() -> str:
    """Return a new field encryption key: 32 random bytes, URL-safe base64.

    This is the key format Fernet (``cryptography``) expects, which E12-02 uses
    to encrypt the CFBD API key stored in the database.
    """
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


@dataclass(frozen=True, slots=True, kw_only=True)
class PersistedKey:
    """A secret that falls back to a generated file when its variable is unset."""

    env_name: str
    file_name: str
    generate: Callable[[], str]


PERSISTED_KEYS: tuple[PersistedKey, ...] = (
    PersistedKey(
        env_name="SECRET_KEY",
        file_name="secret_key",
        generate=generate_secret_key,
    ),
    PersistedKey(
        env_name="FIELD_ENCRYPTION_KEY",
        file_name="field_encryption_key",
        generate=generate_field_encryption_key,
    ),
)


def _env_value(environ: MutableMapping[str, str], name: str) -> str:
    """Return the stripped value of ``name`` in ``environ``, or ``""`` if unset."""
    # A private reader: the process-wide ``config.env.env`` registry belongs to
    # the settings, which register these names themselves.
    return Env(environ).get_str(
        name,
        default="",
        description=f"{name}, checked before falling back to its key file.",
        secret=True,
    )


def data_dir(environ: MutableMapping[str, str]) -> Path:
    """Return ``DATA_DIR`` from ``environ``, or the default when it is unset."""
    return Path(
        Env(environ).get_str(
            "DATA_DIR",
            default=DEFAULT_DATA_DIR,
            description=DATA_DIR_DESCRIPTION,
        )
    )


def read_key_file(path: Path) -> str | None:
    """Return the key stored at ``path``, or ``None`` if there is no such file.

    Raises:
        ImproperlyConfigured: If the file is empty or cannot be read. An empty
            key file is never replaced silently: for the encryption key that
            would make every encrypted value unreadable.
    """
    try:
        value = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise ImproperlyConfigured(
            f"Cannot read the key file {path}: {_reason(error)}"
        ) from None
    if not value:
        raise ImproperlyConfigured(
            f"The key file {path} is empty. Restore it from a backup, or delete it "
            "to generate a new key (see docs/docker.md before deleting "
            "field_encryption_key)."
        )
    _restrict_mode(path)
    return value


def _restrict_mode(path: Path) -> None:
    """Narrow a key file that others can read to 0600, warning when it changes."""
    try:
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            path.chmod(KEY_FILE_MODE)
            logger.warning(
                "Key file %s was readable by other users (mode %o); set it to 0600",
                path,
                mode,
            )
    except OSError as error:
        # The key is usable anyway; a read-only volume should not stop startup.
        logger.warning("Could not check the mode of %s: %s", path, _reason(error))


def write_key_file(path: Path, value: str) -> str:
    """Store ``value`` at ``path`` unless a key is already there; return the key.

    The key is written in full to a private temporary file, which is then
    hard-linked into place. Linking fails if ``path`` exists, so when several
    containers start at once exactly one key wins and nobody reads a half
    written file. The losers return the winner's key.

    Raises:
        ImproperlyConfigured: If the directory cannot be created or written.
    """
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, KEY_FILE_MODE
        )
        try:
            # The umask can only remove bits, but set the mode explicitly anyway.
            os.fchmod(descriptor, KEY_FILE_MODE)
            os.write(descriptor, f"{value}\n".encode("ascii"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            os.link(temporary, path)
        except FileExistsError:
            existing = read_key_file(path)
            if existing is not None:
                return existing
            raise  # pragma: no cover  # deleted between link and read
    except OSError as error:
        raise ImproperlyConfigured(
            f"Cannot save a generated key to {path}: {_reason(error)}. Mount a "
            "writable volume at DATA_DIR, or set the key's environment variable."
        ) from None
    finally:
        temporary.unlink(missing_ok=True)
    return value


def _reason(error: BaseException) -> str:
    """Return a short reason for ``error`` that never contains file contents."""
    if isinstance(error, OSError) and error.strerror is not None and error.strerror:
        return error.strerror
    return type(error).__name__


def ensure_secret_keys(environ: MutableMapping[str, str] | None = None) -> None:
    """Make every persisted key available in ``environ``, generating any missing.

    This is the entrypoint's pre-setup hook. It runs on every container start
    and is idempotent: a key already in the environment or in ``DATA_DIR`` is
    used as is.

    Args:
        environ: The environment to read and update; ``os.environ`` by default.

    Raises:
        ImproperlyConfigured: If a key file is unusable or cannot be written.
    """
    target = os.environ if environ is None else environ
    directory = data_dir(target)
    for key in PERSISTED_KEYS:
        if _env_value(target, key.env_name):
            continue
        path = directory / key.file_name
        value = read_key_file(path)
        if value is None:
            value = write_key_file(path, key.generate())
            # WARNING, because logging is not configured yet and only warnings
            # reach stderr; the operator should know to back this file up.
            logger.warning(
                "Generated %s and saved it to %s. Keep %s on a persistent "
                "volume and back it up.",
                key.env_name,
                path,
                directory,
            )
        target[key.env_name] = value


def load_persisted_keys(
    directory: Path, environ: MutableMapping[str, str] | None = None
) -> None:
    """Export saved keys whose variables are unset, without generating any.

    The settings call this before reading the keys, so commands run outside
    the entrypoint use the same keys as the roles.

    Args:
        directory: The data directory holding the key files.
        environ: The environment to update; ``os.environ`` by default.

    Raises:
        ImproperlyConfigured: If a key file exists but is unusable.
    """
    target = os.environ if environ is None else environ
    for key in PERSISTED_KEYS:
        if _env_value(target, key.env_name):
            continue
        value = read_key_file(directory / key.file_name)
        if value is not None:
            target[key.env_name] = value
