# Data quality checks

After every sync run (succeeded or failed) the orchestrator calls
`stats.services.data_quality.run_quality_checks`. The checks look at what is
stored for the run's season. Findings are advisory: a check never blocks or
fails a sync, and a check that raises is logged and counted as `-1` while the
others still run.

| Check | Flags |
| --- | --- |
| `completed_without_score` | A `Game` with `completed=True` and a missing home or away score |
| `duplicate_game` | Two or more games with the same two teams (either side home) in the same season type and week. `cfbd_id` is unique, so this catches a second id for one pairing |
| `team_without_season` | A `Team` with no `TeamSeason` in any season (global, not per season) |
| `stat_out_of_range` | A `TeamSeasonStat` or `PlayerSeasonStat` that is NaN, infinite or outside the range for its `StatDefinition.unit` |

Ranges live in `stats/services/stat_ranges.py`. They are wide on purpose, to
catch parsing slips (a fraction stored as a percentage, a count in the
millions) and not a poor season. A stat key can override its unit's range; the
season-total PPA stats and `team.sp_rating` do: the former are sums over a
season's plays, the latter is negative for below-average teams.

## Where findings go

- `SyncRun.quality_checked_at` and `SyncRun.quality_summary` (a count per
  check, uncapped).
- `DataQualityFinding` rows, at most 100 per check and run. A rerun replaces
  them.
- The log: one warning per check with the count and the first five subjects.
- The Data quality panel on `/ops/`, which shows the latest checked run.

Each check with findings links to `/ops/quality/<check>/`, a staff-only page
(404 for everyone else) that lists every stored finding for the latest checked
run, 25 to a page. It states the full count from `quality_summary` and says
when more issues were found than stored. Games and teams a finding names are
linked, and out-of-range stats show their value and the allowed range. Add
`?run=<id>` to look at an older checked run.

The checks read the database only and never call CFBD, so they cost no quota.

## Adding a check

Write a function `(season: int) -> Iterator[tuple[subject, message]]`, add its
name to `DataQualityFinding.Check` (a migration is needed for the choices) and
to `CHECKS`.
