"""Run commands in the stack under test and read what only the server knows."""

import logging
import subprocess  # nosec B404  # runs the stack's own commands, never user input

from e2e.support.config import CONFIG

logger = logging.getLogger(__name__)

# `seed_dev_data` and `replay_season` refuse to run under the production
# settings, because they write fixtures and rewrite game rows. The image holds
# every setting module, so these commands run with the dev ones.
DEV_SETTINGS = "DJANGO_SETTINGS_MODULE=config.settings.dev"


def run_in_stack(*command: str, timeout: int = 300) -> str:
    """Run ``command`` in the web container and return what it printed (stdout).

    Raises:
        subprocess.CalledProcessError: The command exited non-zero. Its output
            is logged first, so a CI log shows why.
    """
    full = [*CONFIG.exec_prefix, *command]
    logger.info("Running in the stack: %s", " ".join(full))
    result = subprocess.run(  # nosec B603  # fixed argument list, no shell
        full, capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode != 0:
        logger.error(
            "Command failed (%s):\n%s%s",
            result.returncode,
            result.stdout,
            result.stderr,
        )
        raise subprocess.CalledProcessError(
            result.returncode, full, result.stdout, result.stderr
        )
    return result.stdout


def manage(*args: str, timeout: int = 300) -> str:
    """Run ``manage.py`` with the development settings and return its output."""
    return run_in_stack(
        "env", DEV_SETTINGS, "python", "manage.py", *args, timeout=timeout
    )


def read_setup_token() -> str:
    """Return the one-time first-admin token the stack saved to its data folder."""
    return run_in_stack("cat", f"{CONFIG.data_dir}/setup_token").strip()
