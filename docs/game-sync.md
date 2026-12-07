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

## Division I only

Only games with an FBS or FCS team are stored. `/games` returns every NCAA
game, so a Division II or III team playing another lower-division team (or an
unclassified one) is skipped, and the run logs how many. Skipped games still
count as being in the feed, so the `missing_from_feed` check does not flag a
stored game just because it is not Division I.

Rows stored before this rule are not deleted by the sync. To remove them, delete
the `Game` rows whose two `TeamSeason`s are both classified `other`.

`/teams` lists FBS and FCS (and also Division II and III, which the teams sync
skips), so a Division II or III opponent of an FBS or FCS team has no
`TeamSeason`. The games sync creates a `Team` and a `TeamSeason` for it from the
`/games` row, with classification `other` (or `fcs`/`fbs` if CFBD says so and
the teams sync has not stored it yet). Existing rows are never edited here.

## Flags for E8-06

- `cancelled`: set when CFBD lists the game as finished (`completed: true`)
  with no points for either side, which is how an unplayed game arrives (see
  below). A missing score on one side only (a forfeit) is not cancelled, nor is
  a game that has not been played yet. `/games` has no `status` field, so none
  is read.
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
  finished season), so `cancelled` is derived from the scores (E5-22).
- Two of the 3,745 regular-season games have missing scores while `completed`
  is `true`: week 9 Sul Ross State vs Angelo State (home points null, away 62)
  and week 12 Delta State vs Kentucky State (both null, no line scores). Both
  are Division II against Division II, so no FBS or FCS game in 2025 needed a
  cancelled flag. The rule is built on the Delta State game; no FBS or FCS
  cancellation has been recorded, so whether CFBD marks one the same way is
  still unconfirmed.
- Postseason games carry `week` 1 and up and a `playoff` object (round, seeds,
  bowl name).
