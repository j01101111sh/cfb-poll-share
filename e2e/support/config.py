"""Where the stack under test is and how to reach its management commands."""

import os
import shlex
from dataclasses import dataclass, field

# A desktop and the narrowest supported phone (360 px, see CLAUDE.md).
VIEWPORTS: dict[str, dict[str, int]] = {
    "desktop-1280": {"width": 1280, "height": 900},
    "phone-360": {"width": 360, "height": 800},
}


def selected_viewports() -> dict[str, dict[str, int]]:
    """Return the viewports to run: all of them, or those named in ``E2E_VIEWPORTS``.

    ``E2E_VIEWPORTS`` is a comma-separated list of ``VIEWPORTS`` keys. CI runs
    one pass per job this way (see docs/ci.md); an unknown name is an error, so a
    typo cannot silently run nothing.
    """
    named = [
        item.strip()
        for item in os.environ.get("E2E_VIEWPORTS", "").split(",")
        if item.strip()
    ]
    unknown = [name for name in named if name not in VIEWPORTS]
    if unknown:
        raise ValueError(
            f"Unknown E2E_VIEWPORTS {unknown}; choose from {list(VIEWPORTS)}"
        )
    return {name: VIEWPORTS[name] for name in named} if named else dict(VIEWPORTS)


def _exec_prefix() -> list[str]:
    """Return the command prefix that runs a command inside the web container."""
    return shlex.split(os.environ.get("E2E_EXEC", ""))


@dataclass(frozen=True)
class StackConfig:
    """Settings read from ``E2E_*`` environment variables.

    Attributes:
        base_url: Address the browser opens. Must match the stack's
            ``APP_BASE_URL`` or Django rejects the host.
        exec_prefix: Words placed before every command run "inside" the stack,
            such as ``docker compose exec -T web``. Empty runs on this machine.
        data_dir: Where the stack keeps ``setup_token``.
        admin_username: Username the first admin is claimed with.
        admin_password: Password the first admin is claimed with.
        chromium_path: Optional Chromium binary, for machines where Playwright's
            own download is not available.
    """

    base_url: str = field(
        default_factory=lambda: os.environ.get(
            "E2E_BASE_URL", "http://localhost:8000"
        ).rstrip("/")
    )
    exec_prefix: list[str] = field(default_factory=_exec_prefix)
    data_dir: str = field(
        default_factory=lambda: os.environ.get("E2E_DATA_DIR", "/data")
    )
    admin_username: str = field(
        default_factory=lambda: os.environ.get("E2E_ADMIN_USERNAME", "e2e-admin")
    )
    admin_password: str = field(
        default_factory=lambda: os.environ.get(
            "E2E_ADMIN_PASSWORD", "e2e-only-Zq7-passphrase"
        )
    )
    chromium_path: str | None = field(
        default_factory=lambda: os.environ.get("E2E_CHROMIUM_PATH") or None
    )


CONFIG = StackConfig()
