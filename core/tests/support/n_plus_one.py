"""Fail a test when application code repeats a lazy query (django-zeal).

zeal on its own counts repeats over the whole test, so a test that calls a
service twice, or loops in the test itself, would be reported. Here a repeat
counts only when one call into the application (a service, a request, a command
or a task) runs the same lazy query twice.
"""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType

from zeal import NPlusOneError, zeal_context
from zeal.signals import nplusone_detected

ROOT = (
    Path(__file__).resolve().parents[3]
)  # The demo community seed calls the ordinary services once per demo item, so
# nothing under it is reported. It only ever runs on a development database.
DEMO_DATA = "core/services/dev_community/"

# Repeated queries that are intended, as (query, "path::function") and why. The
# query is the text zeal reports, such as "stats.Game.get()".
ALLOWED: dict[tuple[str, str], str] = {
    (
        "accounts.NotificationPreference.get()",
        "accounts/services/notification_preferences.py::save_choices",
    ): ("One upsert per notification kind, a short fixed list."),
    ("accounts.User.get()", "core/middleware/feature_gate.py::__call__"): (
        "Django's own views (admin) load another user; the frame is the pass-through."
    ),
    (
        "sessions.Session.get()",
        "accounts/middleware/user_time_zone.py::_display_zone",
    ): ("Django reloads the session when a password change cycles it."),
    ("auth.Group.get()", "core/services/startup.py::run_startup_hooks"): (
        "Startup hooks, once per start, over a few fixed rows."
    ),
    ("forum.Category.get()", "forum/services/categories.py::seed_categories"): (
        "Startup seed over a short fixed list of categories."
    ),
    ("stats.Game.get()", "predictions/services/picks.py::_still_lockable"): (
        "Each pick locks its own game row before it is written."
    ),
    ("stats.Game.get()", "predictions/services/lock_sweep.py::record_missed_locks"): (
        "Each missed lock locks its own game row."
    ),
    (
        "predictions.PredictiveModel.get()",
        "predictions/services/replay.py::_fingerprint",
    ): ("Read before and after a replay on purpose, to compare."),
    ("predictions.GradeResult.get()", "predictions/services/grading.py::grade_picks"): (
        "One upsert per model for a game; bulk upsert tracked in #888."
    ),
    (
        "predictions.ModelWeekSummary.get()",
        "predictions/services/result_summaries.py::_upsert_week",
    ): ("One upsert per summary row; bulk upsert tracked in #888."),
    ("stats.Team.get()", "stats/services/sync_games.py::_resolve_team_seasons"): (
        "Creates only teams not yet stored; bulk insert tracked in #888."
    ),
    ("stats.Season.get()", "stats/services/sync_games.py::_store"): (
        "One season row per sync call; a test or seed syncs many seasons."
    ),
    ("stats.Poll.get()", "stats/services/sync_polls.py::_store"): (
        "One upsert per poll in a release; bulk upsert tracked in #888."
    ),
    ("stats.RawBody.get()", "stats/services/raw_archive.py::read_body"): (
        "The export reads one response body at a time to bound memory."
    ),
    ("stats.Season.get()", "rankings/services/draft.py::build_draft"): (
        "The form checks the season of each draft it is asked to build."
    ),
    ("stats.CfbdQuotaState.get()", "stats/models/cfbd_quota_state.py::load"): (
        "The one quota row is re-read so another process's count is seen."
    ),
    (
        "rankings.RankingConfig.components",
        "rankings/services/config_hash.py::compute_config_hash",
    ): ("The hash is recomputed on each save of a config."),
    (
        "rankings.RankingConfig.manual_entries",
        "rankings/services/ranking_results.py::_manual_results",
    ): ("A comparison builds two rankings, one query each."),
    (
        "rankings.RankingConfig.points_rules",
        "rankings/services/game_points.py::config_rules",
    ): ("A comparison computes the ranking twice, one query each."),
    (
        "accounts.NotificationPreference.get()",
        "core/services/dev_community/users.py::_notification_settings",
    ): ("Development demo data only."),
    (
        "stats.BettingLine.get()",
        "core/services/dev_community/demo_schedule.py::_add_games",
    ): ("Development demo data only."),
    ("predictions.GradedScore.get()", "predictions/services/grading.py::grade_game"): (
        "One marker row per graded game; bulk upsert tracked in #888."
    ),
    (
        "predictions.MissedLock.get()",
        "predictions/services/lock_sweep.py::record_missed_locks",
    ): ("One row per missed lock, inside that game's row lock."),
    (
        "predictions.ModelSeasonSummary.get()",
        "predictions/services/result_summaries.py::_roll_up_season",
    ): ("One upsert per season summary; bulk upsert tracked in #888."),
    ("stats.TeamSeason.get()", "stats/services/sync_games.py::_resolve_team_seasons"): (
        "Creates only teams not yet stored; bulk insert tracked in #888."
    ),
    ("stats.RawBody.get()", "stats/services/raw_archive.py::record"): (
        "One archive row per CFBD response, stored as it arrives."
    ),
    (
        "rankings.RankingConfig.manual_entries",
        "rankings/services/config_hash.py::compute_config_hash",
    ): ("The hash is recomputed on each save of a config."),
    (
        "rankings.RankingConfig.stages",
        "rankings/services/config_hash.py::stages_payload",
    ): ("The hash is recomputed on each save of a config."),
    ("accounts.User.get()", "predictions/services/replay.py::_replay_user"): (
        "Each replay run looks up the one replay account."
    ),
    ("rankings.Ballot.get()", "rankings/services/group_poll.py::designate_ballot"): (
        "One ballot per call; only demo data calls it for many members."
    ),
    ("stats.Season.get()", "stats/services/sync_teams.py::_store"): (
        "One season row per sync call."
    ),
    ("stats.Season.get()", "stats/services/sync_polls.py::_store"): (
        "One season row per sync call."
    ),
    ("stats.Season.get()", "stats/services/sync_ratings.py::sync_ratings"): (
        "One season row per sync call."
    ),
}


def _is_application(filename: str) -> bool:
    """Return whether ``filename`` is this project's code, not a test or a library."""
    path = Path(filename)
    if not path.is_relative_to(ROOT):
        return False
    parts = path.relative_to(ROOT).parts
    return not ({"tests", "e2e", ".venv"} & set(parts)) and parts[-1] != "conftest.py"


def _application_frames() -> list[FrameType]:
    """Return the application's frames on the stack, innermost first."""
    frames: list[FrameType] = []
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        if _is_application(frame.f_code.co_filename):
            frames.append(frame)
        frame = frame.f_back
    return frames


@contextmanager
def fail_on_n_plus_one() -> Generator[None]:
    """Raise ``NPlusOneError`` for a lazy query repeated within one call."""
    # Frames are kept as keys, so a later call can never reuse an earlier one's.
    seen: set[tuple[str, str, int, FrameType]] = set()

    def check(sender: object, exception: Exception, **kwargs: object) -> None:
        """Record one lazy query and raise when its call has run it before."""
        frames = _application_frames()
        paths = [
            Path(frame.f_code.co_filename).relative_to(ROOT).as_posix()
            for frame in frames
        ]
        if not paths or any(path.startswith(DEMO_DATA) for path in paths):
            return
        query = str(exception).removeprefix("N+1 detected on ")
        site = frames[0]
        path = paths[0]
        function = f"{path}::{site.f_code.co_name}"
        key = (query, path, site.f_lineno, frames[-1])
        if key not in seen:
            seen.add(key)
        elif (query, function) not in ALLOWED:
            raise NPlusOneError(
                f"N+1 detected on {query} at {path}:{site.f_lineno} in "
                f"{site.f_code.co_name} (see docs/testing.md)"
            )

    nplusone_detected.connect(check, weak=False)
    try:
        with zeal_context():
            yield
    finally:
        nplusone_detected.disconnect(check)
