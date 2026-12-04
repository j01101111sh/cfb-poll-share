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
  The `status` field is unverified against the live API.
- `missing_from_feed`: set when a stored, unfinished game is absent from a feed
  that covers it (same season, season type and, for a week run, week). Cleared
  when the game reappears. An empty feed flags nothing. A game that moved to
  another week is flagged by a week run until a full-season run sees it again.

## Unverified

Response shapes come from `cfbd-python` and the hand-written fixtures in
`core/tests/fixtures/cfbd/`. Whether `/games` without a `classification`
parameter returns FCS games is unverified; until a real recording exists, FCS
coverage rests on that assumption.
