# Players and season rosters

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

While `FEATURE_PLAYER_STATS` is off (the default) this sync makes no call and writes nothing; rows stored while it was on are kept (docs/runtime-settings.md).

`/stats/player/season` is also season-wide but carries no position, jersey or
class year, so it cannot replace `/roster`.

A real 2025 recording (`roster.json`) shows that omitting `team` returns every
roster in one response (30,031 rows, FCS teams included). Each row has a string
`id`, `firstName`, `lastName`, `team`, `position` (null on 814 rows), `jersey`
(null on 1,097) and `year`. `year` is 1 to 4 for class year but is also sent as
`0` and as the season (`2025`) on some rows; `parse_roster` keeps 1 to 4 and
stores anything else as null (E5-20 regression).

## Team resolution

CFBD names the team by school. Rows are resolved to the season's `TeamSeason` by
school name, then by alternate name (a school name always wins over another
team's alternate). A row whose team does not resolve is skipped and logged once
per team, never guessed, so `teams` must run first for the same season.
