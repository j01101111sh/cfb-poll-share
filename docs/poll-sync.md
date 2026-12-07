# Poll sync (E5-10)

`stats.services.sync_polls.sync_polls` is registered as the `polls` resource and
depends on `games`, so `available_from` has kickoffs to read. It is not
`essential`: the quota guard may pause it. It follows
[ADR 0005](adr/0005-data-model-and-stat-storage.md).

## Models

| Model | Key | Holds |
| --- | --- | --- |
| `Poll` | `(season, season_type, week, poll_type)` | `poll_type` is `ap`, `coaches` or `cfp`. `first_seen_at`, `available_from`. |
| `PollEntry` | `(poll, team_season)` | `rank`, `points`, `first_place_votes` (null if CFBD omits them). |

## No lookahead

CFBD gives no release time, so each poll is pinned two ways:

- `first_seen_at` is set once, when the poll is first stored. The sync never
  rewrites it. Baselines for live picks must use it.
- `available_from` is the earliest kickoff of the same season, season type and
  week, recomputed every run because games may sync later or move. It is for
  backfills only, and is null when no game of that week is stored.

E9-04 owns the baseline rule; it must never pick a poll of a later week than
the game.

## What is stored

Only AP, Coaches and CFP polls. FCS, Division II and III polls are ignored. A
poll with no usable ranks is never created, so CFP rankings exist only for the
weeks they were published. Ranked teams are matched by CFBD team id, then by
school or alternate name within the season; an unmatched team is logged and
skipped. Entries are never deleted, only upserted; a poll that loses a team logs
a warning.

## CFBD calls (quota-impact)

1 call per run: `/rankings?year=` for a whole season (every week, both season
types), or `/rankings?year=&seasonType=regular&week=` for one week. Per month:
1 per run, so about 4 to 5 for a weekly in-season schedule plus 1 per backfilled
season. The exact schedule belongs to E5-14.

Verified against a 2025 recording (`rankings_2025.json`): the poll names are
`AP Top 25`, `Coaches Poll` and `Playoff Committee Rankings`, which are kept,
and `FCS Coaches Poll`, `AFCA Division II Coaches Poll` and `AFCA Division III
Coaches Poll`, which are ignored. Every rank has `teamId`, `school`,
`conference`, `points` and `firstPlaceVotes`. `isFinal` is null on most polls.
