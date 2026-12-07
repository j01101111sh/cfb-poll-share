# Games and kickoff changes (E5-05)

`stats.services.sync_games.sync_games` is registered as the `games` resource and
depends on `teams`. It follows ADR 0005: diff, then upsert only what changed.

## Models

| Model | Key | Holds |
| --- | --- | --- |
| `Game` | `cfbd_id` | Season, week, season type, `start_date` (aware UTC), `start_time_tbd`, `neutral_site`, `conference_game`, home and away `TeamSeason`, points, `completed`, `cancelled`, `missing_from_feed`. |
| `KickoffChange` | `(game, changed_at)` | Append-only. Previous and new `start_date` and TBD flag, and the `SyncRun` that saw it. |

## CFBD calls

The resource is registered `essential=True`, so the quota budget guard (E5-16) does not pause it.

- Full season: 2 calls per run, `/games?year=&seasonType=regular` and
  `seasonType=postseason`.
- One week: 1 call, `/games?year=&seasonType=regular&week=`.

## Kickoff changes

A change to `start_date` or `start_time_tbd` on a stored game appends a
`KickoffChange`. After the transaction commits, `stats.signals.kickoff_changed`
is sent with `game` and `change`. The lock scheduler (E8-05) is expected to
connect to it; nothing listens yet.

## Opponents outside FBS and FCS

`/teams` lists only FBS and FCS, so a Division II or III opponent has no
`TeamSeason`. The games sync creates a `Team` and a `TeamSeason` for it from the
`/games` row, with classification `other` (or `fcs`/`fbs` if CFBD says so and
the teams sync has not stored it yet). Existing rows are never edited here.

## Flags for E8-06

- `cancelled`: set when the row has a `status` of `canceled` or `cancelled`.
  Real `/games` rows have no `status`, so this never fires today (see below).
- `missing_from_feed`: set when a stored, unfinished game is absent from a feed
  that covers it (same season, season type and, for a week run, week). Cleared
  when the game reappears. An empty feed flags nothing. A game that moved to
  another week is flagged by a week run until a full-season run sees it again.

## Verified against a recording

From `games_2025_regular.json` and `games_2025_postseason.json` (3,745 and 86
games):

- `/games` without a `classification` returns FCS games and games against
  Division II and III teams. A side's classification is `fbs`, `fcs`, `ii`,
  `iii` or null (47 away and 16 home sides); `ii`, `iii` and null all map to
  `other`.
- There is **no `status` field**. Every game has `completed` (all `true` for a
  finished season). So `cancelled` is never set from real data today. A few
  finished games have null points (2 home, 1 away of 3,745) and may be the
  cancelled or forfeited ones; the recorder now keeps such rows, so a
  re-recording will show what they look like before `cancelled` is derived.
- Postseason games carry `week` 1 and up and a `playoff` object (round, seeds,
  bowl name).
