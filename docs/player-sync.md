# Players and season rosters (E5-06)

`stats.services.sync_players.sync_players` is registered as the `players`
resource and runs after `teams`. It follows ADR 0005: diff, then upsert only
what changed (`stats.services.diff_upsert`).

## Models

| Model | Key | Holds |
| --- | --- | --- |
| `Player` | `cfbd_id` (string) | Name. |
| `PlayerSeason` | `(player, season, team_season)` | Position, jersey (null if unlisted), class year (null if unlisted). |

A transfer is a second `PlayerSeason` row, either for the same season on
another team or in a later season. The sync never deletes, so the earlier row
stays.

## Source and CFBD calls

The source is `GET /roster?year=<season>` **without `team`**, which returns
every roster in one response. The alternative, `/roster?team=&year=`, costs one
call per team (about 130 for FBS). So a full or backfill run costs **1 call per
season**; a ten-season backfill costs 10 calls. A run narrowed to one week skips
the sync (zero calls) when that season already has roster rows.

`/stats/player/season` is also season-wide but carries no position, jersey or
class year, so it cannot replace `/roster`.

The response shape comes from the `cfbd-python` models, not the live API, and
`core/tests/fixtures/cfbd/roster_example.json` is hand-written. Unverified:
that omitting `team` returns every FBS roster in one response (and not a
truncated one), and that `year` is the eligibility year (1 to 4). If a live
recording shows otherwise, change `sync_players` and this page.

## Team resolution

CFBD names the team by school. Rows are resolved to the season's `TeamSeason` by
school name, then by alternate name (a school name always wins over another
team's alternate). A row whose team does not resolve is skipped and logged once
per team, never guessed, so `teams` must run first for the same season.
