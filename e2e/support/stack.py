"""Run commands in the stack under test and read what only the server knows."""

import logging
import os
import subprocess  # nosec B404  # runs the stack's own commands, never user input
from pathlib import Path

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
    # The replay harness freezes the clock with time-machine, a development
    # dependency the image does not ship. The CI script installs it somewhere
    # outside the virtualenv and names that folder here.
    extra_path = os.environ.get("E2E_EXTRA_PYTHONPATH")
    path_env = [f"PYTHONPATH={extra_path}"] if extra_path is not None else []
    return run_in_stack(
        "env",
        DEV_SETTINGS,
        *path_env,
        "python",
        "manage.py",
        *args,
        timeout=timeout,
    )


def read_setup_token() -> str:
    """Return the one-time first-admin token the stack saved to its data folder."""
    return run_in_stack("cat", f"{CONFIG.data_dir}/setup_token").strip()


SEED_GRADED_SCRIPT = Path(__file__).with_name("seed_graded_picks_script.py")


def seed_graded_picks(model_slug: str) -> int:
    """Lock ``model_slug`` and give it three graded picks; return how many were made.

    The sample season is too small for a replay to make picks, so this runs
    ``seed_graded_picks_script.py`` in the stack (see that file for why).
    """
    output = run_in_stack(
        "env",
        DEV_SETTINGS,
        f"E2E_MODEL_SLUG={model_slug}",
        "python",
        "manage.py",
        "shell",
        "-c",
        SEED_GRADED_SCRIPT.read_text(encoding="utf-8"),
    )
    marker = "seeded "
    line = next(item for item in output.splitlines() if item.startswith(marker))
    return int(line.removeprefix(marker))


SEED_PLAYERS_SCRIPT = Path(__file__).with_name("seed_players_script.py")


def seed_sample_players() -> int:
    """Add the synthetic sample players and return how many there are.

    The recorded sample season has none, so this runs ``seed_players_script.py``
    in the stack (see that file). Safe to run twice.
    """
    output = run_in_stack(
        "env",
        DEV_SETTINGS,
        "python",
        "manage.py",
        "shell",
        "-c",
        SEED_PLAYERS_SCRIPT.read_text(encoding="utf-8"),
    )
    marker = "seeded "
    line = next(item for item in output.splitlines() if item.startswith(marker))
    return int(line.removeprefix(marker))


def run_shell(code: str, **env: str) -> str:
    """Run Python ``code`` in the stack's ``manage.py shell`` and return its output.

    ``env`` is passed to the script as environment variables, so a test can hand
    it a username or slug without building source text. Uses the development
    settings, like the other seed helpers.
    """
    return run_in_stack(
        "env",
        DEV_SETTINGS,
        *(f"{name}={value}" for name, value in env.items()),
        "python",
        "manage.py",
        "shell",
        "-c",
        code,
    )


SEED_FIELD_SCRIPT = Path(__file__).with_name("seed_field_script.py")


def seed_playoff_field() -> int:
    """Enter a 2025 12-team field that stays open; return the seed count.

    Runs ``seed_field_script.py`` in the stack (see that file for why the staff
    form's alphabetical choice is not used).
    """
    output = run_in_stack(
        "env",
        DEV_SETTINGS,
        "python",
        "manage.py",
        "shell",
        "-c",
        SEED_FIELD_SCRIPT.read_text(encoding="utf-8"),
    )
    marker = "seeded "
    line = next(item for item in output.splitlines() if item.startswith(marker))
    return int(line.removeprefix(marker))


SEED_BOX_SCORES_SCRIPT = Path(__file__).with_name("seed_box_scores_script.py")


def seed_box_scores() -> int:
    """Add synthetic rushing yards for every played 2025 game; return the row count.

    Options that work from games need box-score rows, which the recorded sample
    lacks. Runs ``seed_box_scores_script.py`` in the stack (see that file). Safe
    to run twice.
    """
    output = run_in_stack(
        "env",
        DEV_SETTINGS,
        "python",
        "manage.py",
        "shell",
        "-c",
        SEED_BOX_SCORES_SCRIPT.read_text(encoding="utf-8"),
    )
    marker = "seeded "
    line = next(item for item in output.splitlines() if item.startswith(marker))
    return int(line.removeprefix(marker))


SEED_RATINGS_SCRIPT = Path(__file__).with_name("seed_ratings_script.py")
SEED_PLAYER_GAMES_SCRIPT = Path(__file__).with_name("seed_player_games_script.py")


def _run_seed(script: Path) -> str:
    """Run a seed script in the stack and return the text after its ``seeded`` marker."""
    output = run_in_stack(
        "env",
        DEV_SETTINGS,
        "python",
        "manage.py",
        "shell",
        "-c",
        script.read_text(encoding="utf-8"),
    )
    marker = "seeded "
    line = next(item for item in output.splitlines() if item.startswith(marker))
    return line.removeprefix(marker)


def seed_ratings() -> str:
    """Store week 3 SP+ and FPI snapshots and SP+ season stats for the 2025 teams.

    The recorded sample has no computer ratings (see ``seed_ratings_script.py``).
    Returns the script's ``<written> of <expected>`` report. Safe to run twice.
    """
    return _run_seed(SEED_RATINGS_SCRIPT)


def seed_player_games() -> int:
    """Give the four sample players a game log; return how many rows were written.

    Runs ``seed_player_games_script.py`` after the players exist. Safe to run twice.
    """
    return int(_run_seed(SEED_PLAYER_GAMES_SCRIPT))


SEED_EFFICIENCY_SCRIPT = Path(__file__).with_name("seed_efficiency_script.py")


def seed_efficiency_counts() -> int:
    """Add per-game efficiency counts to the sample and return the rows written.

    The sample has box scores only, so this runs ``seed_efficiency_script.py`` in
    the stack (see that file). Safe to run twice.
    """
    return int(_run_seed(SEED_EFFICIENCY_SCRIPT))
