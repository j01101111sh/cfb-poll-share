"""Post-sync data quality checks (E5-17).

After each sync run the orchestrator calls ``run_quality_checks``. It looks for
games marked completed without scores, duplicate games, teams that have no
``TeamSeason`` and stat values outside plausible ranges. Findings are stored on
the run, logged and shown on the ops dashboard. A check never raises into the
sync and never blocks it.
"""

import logging
from collections import defaultdict
from collections.abc import Callable, Iterator

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from stats.models import (
    DataQualityFinding,
    Game,
    PlayerSeasonStat,
    SyncRun,
    Team,
    TeamSeasonStat,
)
from stats.services.stat_ranges import out_of_range

logger = logging.getLogger(__name__)

Check = DataQualityFinding.Check

# Rows stored per check and run; the summary still counts every finding.
MAX_STORED_PER_CHECK = 100
# Subjects named in the log line of one check.
LOG_SAMPLE = 5

type Finding = tuple[str, str]
type CheckFunction = Callable[[int], Iterator[Finding]]


def check_completed_without_score(season: int) -> Iterator[Finding]:
    """Yield completed games of ``season`` that lack a home or away score."""
    games = Game.objects.filter(season__year=season, completed=True).filter(
        Q(home_points__isnull=True) | Q(away_points__isnull=True)
    )
    for game in games.select_related(
        "home_team_season__team", "away_team_season__team"
    ):
        yield (
            f"Game {game.cfbd_id}",
            f"{game} (week {game.week}) is completed but has no final score.",
        )


def check_duplicate_games(season: int) -> Iterator[Finding]:
    """Yield games that repeat another game's teams in the same week.

    ``cfbd_id`` is unique, so a duplicate is a second id for the same pairing,
    whichever side is home.
    """
    seen: dict[tuple[str, int, frozenset[int]], list[int]] = defaultdict(list)
    rows = Game.objects.filter(season__year=season).values_list(
        "cfbd_id", "season_type", "week", "home_team_season_id", "away_team_season_id"
    )
    for cfbd_id, season_type, week, home_id, away_id in rows:
        seen[(season_type, week, frozenset((home_id, away_id)))].append(cfbd_id)
    for (season_type, week, _), ids in seen.items():
        if len(ids) > 1:
            listed = ", ".join(str(cfbd_id) for cfbd_id in sorted(ids))
            yield (
                f"Games {listed}",
                f"{len(ids)} games share the same teams in {season_type} week {week}.",
            )


def check_teams_without_season(season: int) -> Iterator[Finding]:
    """Yield teams that have no ``TeamSeason`` in any season.

    A team is only useful through a ``TeamSeason``, so an orphan means a sync
    stopped between writing the two. The check is global; ``season`` is unused.
    """
    del season
    for team in Team.objects.filter(team_seasons__isnull=True):
        yield (f"Team {team.cfbd_id}", f"{team} has no TeamSeason in any season.")


def check_stat_ranges(season: int) -> Iterator[Finding]:
    """Yield team and player stat values outside the plausible range for their unit."""
    team_stats = TeamSeasonStat.objects.filter(team_season__season__year=season)
    for stat in team_stats.select_related("stat_definition", "team_season__team"):
        if out_of_range(
            stat.stat_definition.unit, stat.value, stat.stat_definition.key
        ):
            yield _stat_finding(
                stat.stat_definition.key,
                f"{stat.team_season.team} {season}",
                stat.value,
                stat.stat_definition.unit,
            )
    player_stats = PlayerSeasonStat.objects.filter(player_season__season__year=season)
    for player_stat in player_stats.select_related(
        "stat_definition", "player_season__player"
    ):
        if out_of_range(
            player_stat.stat_definition.unit,
            player_stat.value,
            player_stat.stat_definition.key,
        ):
            yield _stat_finding(
                player_stat.stat_definition.key,
                f"{player_stat.player_season.player} {season}",
                player_stat.value,
                player_stat.stat_definition.unit,
            )


def _stat_finding(key: str, owner: str, value: float, unit: str) -> Finding:
    """Build the subject and message for one out-of-range stat value."""
    return (
        f"{key} for {owner}",
        f"Value {value:g} is outside the plausible range for unit {unit}.",
    )


# Every check, in the order findings are listed.
CHECKS: dict[str, CheckFunction] = {
    Check.COMPLETED_WITHOUT_SCORE: check_completed_without_score,
    Check.DUPLICATE_GAME: check_duplicate_games,
    Check.TEAM_WITHOUT_SEASON: check_teams_without_season,
    Check.STAT_OUT_OF_RANGE: check_stat_ranges,
}


def run_quality_checks(
    run: SyncRun, checks: dict[str, CheckFunction] | None = None
) -> dict[str, int]:
    """Run every check for ``run``'s season, store the findings and log them.

    A check that raises is logged and counted as ``-1`` in the summary; the
    others still run. Earlier findings for the run are replaced, so a rerun
    does not double them. Returns the per-check finding counts.
    """
    summary: dict[str, int] = {}
    stored: list[DataQualityFinding] = []
    for name, check in (CHECKS if checks is None else checks).items():
        try:
            findings = list(check(run.season))
        except Exception:
            # A broken check must not fail the sync or hide the other checks.
            logger.exception("Data quality check %s failed for run %s", name, run.pk)
            summary[name] = -1
            continue
        summary[name] = len(findings)
        stored.extend(
            DataQualityFinding(
                sync_run=run, kind=name, subject=subject[:200], message=message[:300]
            )
            for subject, message in findings[:MAX_STORED_PER_CHECK]
        )
        if findings:
            sample = "; ".join(subject for subject, _ in findings[:LOG_SAMPLE])
            logger.warning(
                "Data quality: %s found %d issue(s) after sync run %s (%s)",
                name,
                len(findings),
                run.pk,
                sample,
            )
    with transaction.atomic():
        DataQualityFinding.objects.filter(sync_run=run).delete()
        DataQualityFinding.objects.bulk_create(stored)
        run.quality_checked_at = timezone.now()
        run.quality_summary = summary
        run.save(update_fields=["quality_checked_at", "quality_summary"])
    return summary
