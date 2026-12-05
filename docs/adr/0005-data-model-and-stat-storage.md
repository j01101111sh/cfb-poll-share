# 0005. Warehouse data model, narrow stat tables and diffed upserts

- Status: Accepted
- Date: 2026-12-03
- Issue: #135 (E5-01)
- Deciders: `j01101111sh`

## Context

Epic 5 fills a local PostgreSQL warehouse from the CollegeFootballData (CFBD)
API. Every later epic reads it: leaderboards (E6), the ranking builder (E7),
predictive models that lock before kickoff (E8) and grading against Vegas lines
and polls (E9). The free tier allows 1,000 calls a month, so syncs must be
cheap, repeatable and safe to re-run.

Constraints that shape the design:

- **Model integrity.** No information from after kickoff may reach a pick or a
  baseline. The warehouse has to make "what was known at time T" answerable
  for kickoffs, lines and polls, and has to say where it cannot.
- **Quota.** Page requests never call CFBD. Raw responses must be kept so a
  stat can be re-derived without spending quota.
- **Shape of the API.** Checked against the generated
  [`cfbd-python` models](https://github.com/CFBD/cfbd-python/tree/main/cfbd/models)
  (API 5.33.3). I could not call the API itself from this environment (the
  host is blocked), so field lists below come from those models, not from live
  responses.
  - `/games` carries ids for both teams (`homeId`, `awayId`), `startDate`,
    `startTimeTBD`, `completed`, `neutralSite`, `conferenceGame`, points,
    conference and a `classification` (`fbs`, `fcs`, `ii`, `iii`) per side.
  - `/stats/season` rows (`team`, `conference`, `statName`, `statValue`) have
    **no team id**, only the school name. Advanced season stats are nested
    objects (`offense`, `defense`) with the same name-only keys.
  - `/games/teams` has `teamId` and a list of name and value stat pairs per team.
  - `/stats/player/season` rows have `playerId` (a string), `team` (name),
    `category`, `statType` and `stat` as a **string**.
  - `/rankings` is one object per week holding polls, each with ranks
    (`rank`, `teamId`, `points`, `firstPlaceVotes`). It has **no release
    timestamp**.
  - `/lines` returns one object per game with a `lines` list, one entry per
    provider: `spread`, `formattedSpread`, `spreadOpen`, `overUnder`,
    `overUnderOpen` and moneylines. It is a snapshot, not a history.

## Options considered

### Stat storage

#### A. Wide tables (one column per stat)

- Pro: one row per team season, simple joins, natural for fixed box scores.
- Con: CFBD adds and renames fields. Every new stat is a migration, and the
  ranking builder would need a column whitelist built from `getattr`.
- Con: nothing to attach metadata (polarity, unit, qualifier) to.
- Con: about 150 team season stats and 400 or more player stats do not fit a
  sensible column count, and sparse by position.

#### B. One JSONB document per entity and season

- Pro: no migrations, one row per entity.
- Con: sorting and range scans on a key inside JSON need an expression index
  per stat, and values lose their type. A leaderboard becomes a sequential scan.
- Con: partial rewrites rewrite the whole document, so a changed stat can't be
  told from an unchanged one.

#### C. Narrow fact tables keyed to `StatDefinition` (chosen)

`(owner, stat_definition, value)` rows, one table per grain.

- Pro: any stat reads the same way, which is what the ranking builder and the
  leaderboard service need. Polarity, unit and qualifiers come from one
  `StatDefinition` row.
- Pro: a new CFBD field is data (a seed row), not a migration.
- Pro: a clean unique key for upserts, and a small index for sorting.
- Con: more rows, and a pivot is needed to show many stats side by side.
- Con: values share one type, so counts and rates are both `float`.

Estimated size per season (estimates from the endpoint shapes, not measured):
team season facts about 40,000 rows, team game facts about 40,000, player
season facts about 100,000 and player game facts about 400,000. That is
comfortable for PostgreSQL 16 with the indexes below.

### Upsert strategy

#### A. `bulk_create(update_conflicts=True)` on every row, every sync

- Pro: one statement per batch, no read.
- Con: **measured** on PostgreSQL 16 with Django 6.1.4: re-sending 5,000
  unchanged rows rewrote every one (`xmin` changed for all). That makes dead
  tuples, bloat and noisy `updated_at` columns, and it breaks the E5-07
  criterion "re-running a sync changes nothing when the source did not change".

#### B. Diff in Python, then `bulk_create(update_conflicts=True)` on changed rows only (chosen)

Load the existing values for the sync's scope, compare, and upsert only new or
changed rows.

- Pro: an unchanged resync writes nothing (measured: 0 rows to write, then 2
  changed rows wrote exactly 2).
- Pro: returns inserted, updated and unchanged counts for `SyncRun`.
- Pro: still safe under a race, because the write is an upsert on the natural
  key.
- Con: one extra read per resource. At these row counts that is milliseconds.

## Decision

Use **narrow fact tables** for all stat values and **diff-then-upsert** with
`bulk_create(update_conflicts=True, unique_fields=…, update_fields=…)` on
natural keys. Keep each raw response, compressed, in PostgreSQL.

### Entities and keys

Each entity has its own `BigAutoField` primary key and a unique natural key
that sync code upserts on. Foreign keys point at primary keys and use
`on_delete=PROTECT`, so history is never removed by deleting a parent.

| Model | Natural key | Notes |
| --- | --- | --- |
| `Season` | `year` | Primary key is the year. |
| `Conference` | `cfbd_id` | Name and abbreviation are not unique keys; independents are a conference. |
| `Team` | `cfbd_id` | Stable identity: school name, mascot, colors, logo. Never holds conference or division. |
| `TeamSeason` | `(team, season)` | `conference` (nullable), `classification` (`fbs`, `fcs`, `other`). Realignment lives here, so past seasons never change. |
| `Player` | `cfbd_id` (string) | Name, birth year if known. |
| `PlayerSeason` | `(player, season, team_season)` | Position, jersey, class year. A transfer is a second row. |
| `Game` | `cfbd_id` | `season`, `week`, `season_type`, `start_date` (aware UTC), `start_time_tbd`, `neutral_site`, `conference_game`, `home_team_season`, `away_team_season`, points, `completed`, `cancelled` and `missing_from_feed` flags. |
| `KickoffChange` | `(game, changed_at)` | Append-only. Owned by E5-05. |
| `Poll` | `(season, season_type, week, poll_type)` | `poll_type` is AP, Coaches or CFP. See "Polls". |
| `PollEntry` | `(poll, team_season)` | `rank`, `points`, `first_place_votes`. |
| `BettingLine` | `(game, provider, fetched_at)` | Append-only. See "Lines". |
| `StatDefinition` | `key` | Owned by E5-03. `entity`, polarity, unit, `is_derived`. |
| `TeamSeasonStat` | `(team_season, stat_definition)` | `value` float. |
| `TeamGameStat` | `(game, team_season, stat_definition)` | |
| `PlayerSeasonStat` | `(player_season, stat_definition)` | Qualifier inputs (games, attempts) are ordinary stats. |
| `PlayerGameStat` | `(game, player_season, stat_definition)` | |

Facts carry no `updated_at`. Provenance comes from the raw archive and
`SyncRun` (E5-12). Games against lower-division opponents link to a
`TeamSeason` with `classification='other'`, created from the `/games` payload
(id, name, classification), because `/teams` lists only the divisions it is
asked for. Stat rows for such teams are not stored unless a definition asks
for them.

```mermaid
erDiagram
    Season ||--o{ TeamSeason : has
    Team ||--o{ TeamSeason : "plays as"
    Conference ||--o{ TeamSeason : "members of"
    Season ||--o{ Game : has
    TeamSeason ||--o{ Game : "home"
    TeamSeason ||--o{ Game : "away"
    Game ||--o{ KickoffChange : logs
    Game ||--o{ BettingLine : has
    Season ||--o{ Poll : has
    Poll ||--o{ PollEntry : ranks
    TeamSeason ||--o{ PollEntry : "ranked as"
    Player ||--o{ PlayerSeason : has
    Season ||--o{ PlayerSeason : has
    TeamSeason ||--o{ PlayerSeason : "rosters"
    StatDefinition ||--o{ TeamSeasonStat : defines
    TeamSeason ||--o{ TeamSeasonStat : has
    StatDefinition ||--o{ TeamGameStat : defines
    Game ||--o{ TeamGameStat : has
    TeamSeason ||--o{ TeamGameStat : has
    StatDefinition ||--o{ PlayerSeasonStat : defines
    PlayerSeason ||--o{ PlayerSeasonStat : has
    StatDefinition ||--o{ PlayerGameStat : defines
    Game ||--o{ PlayerGameStat : has
    PlayerSeason ||--o{ PlayerGameStat : has
```

### Resolving names to ids

Season stats and player stats name teams by school, not id. Each sync builds a
`school name → TeamSeason` map from the season's `TeamSeason` rows (plus
alternate names from `/teams`) and looks every row up in it. A row whose team
does not resolve is skipped and logged once per sync with the name, never
guessed. `PlayerSeason` is resolved from `(playerId, season, team name)`. Stat
strings are parsed in the sync adapter. A value that does not parse is logged
and skipped, never stored as zero.

### Derived stats

Per-game, per-play and margin stats are **not stored**. Each is defined once
as an expression over stored raw facts (`derived_team_stats.EXPRESSIONS`),
with a `StatDefinition` row flagged `is_derived=True`. Python evaluates the
expression for the columns a page shows, and `derived_sql.py` turns the same
expression into SQL so leaderboards can sort and rank by it. A missing input
or a zero divisor gives no value, never zero. Raw facts stay the only source
of truth, so there is nothing to recompute or to drift out of date. Points
per game, points allowed per game and scoring margin read their inputs from
counted `Game` rows (completed, not cancelled, both scores, already kicked off)
and rank the same way. (Amended 2026-12-05 to match the code; the original text
stored derived values as rows.)

### Raw response archive

`RawResponse` holds one row per CFBD call: the `ApiCallLog` row from E5-02
(one-to-one), endpoint, params hash, `sha256` of the body, and `body_gz`
(gzip-compressed JSON bytes in a `BinaryField`). Rules:

- The body lives in its own table and is deferred in default queries, so
  listing runs never reads it.
- Bodies are stored once per `sha256` in `RawBody`, and each `RawResponse`
  points at its body. An unchanged resync (same hash as the latest response
  for the endpoint and params) adds a metadata row and no body, so it costs no
  meaningful space. (Built in E5-19; sharing by hash rather than by
  "reference to the previous response" also covers a body that comes back.)
- Re-deriving stats reads archived bodies and never calls CFBD.
- Retention is set by E5-19: keep every distinct body for the current season
  and the most recent distinct body per endpoint and params for older ones.

PostgreSQL was chosen over files so one `pg_dump` is the whole backup and no
second volume must be kept. Compressed JSON for a season is estimated at a
few megabytes to tens of megabytes (an estimate, still to be measured on a real season; see `docs/cfbd-client.md`). If
that proves wrong, the table can move to media storage without changing
callers.

### Polls

CFBD's poll weeks do not carry a release time. Each `Poll` stores:

- `first_seen_at`: when our sync first stored it. This is the only honest
  "known at" value, and baselines for locked picks must use it.
- `available_from`: the earliest kickoff of any game in the same season,
  season type and week. It is an upper bound for "published before games of
  that week are played" (polls come out before that week's games), used only
  when backfilling history where `first_seen_at` is not meaningful.

The rule for choosing the baseline poll for a game is owned by E9-04, but it
must use `first_seen_at` for live picks and `available_from` for backfills,
and never a poll with a later week than the game. CFP rankings exist only for
the weeks they were published, so no empty polls are created.

### Lines

`BettingLine` rows are append-only: one per `(game, provider, fetched_at)`.
A new row is written only when spread, total or moneyline differ from the
latest stored row for that game and provider, so stable lines don't grow the
table. The unique key and the index `(game, fetched_at)` make "the line as of
time T" a single query: the latest row per provider with `fetched_at <= T`.
The consensus line is a service-level query, not a stored flag, so the rule
(provider consensus, otherwise median, per E5-11) can change without a data
migration.

`spread` is stored from the home team's perspective with the betting
convention that **negative means the home team is favored**, checked against
`formattedSpread` during ingest. CFBD's sign convention could not be verified
against a live response from this environment, so E5-11 must confirm it
against a recorded fixture before relying on it. A mismatch between `spread`
and `formattedSpread` fails the row loudly.

### Season stats are a snapshot, not a history

`TeamSeasonStat` and `PlayerSeasonStat` hold the **latest** value, replaced
on every sync. A season stat read after week 9 includes week-9 games, so
using it for a week-9 pick would leak the future. Therefore:

- Leaderboards (E6) and the ranking builder (E7) may read season stats.
- Predictive models (E8) must **not** read season stats for a pick. They
  build their as-of-week inputs from `TeamGameStat` rows of games with
  `start_date` before the pick's lock time, or from a team snapshot taken at
  lock time and stored with the pick (E8-04).
- This is a model-integrity rule. E8-04 needs a test that fails when a
  season stat is used.

### Writing rules

- Natural-key upserts use `bulk_create(update_conflicts=True,
  unique_fields=…, update_fields=…, batch_size=1000)` on changed rows only.
  Do not rely on primary keys set on returned objects. Re-select by natural
  key when ids are needed.
- Game-level syncs re-sync a week by upserting, then deleting the rows in that
  week's scope that are absent from the payload, in one transaction, so
  corrections that remove a stat flow through.
- Games and teams are never deleted by a sync. A game missing from the feed
  is flagged (`missing_from_feed`), and a cancelled game is flagged
  (`cancelled`).
- All datetimes are aware UTC.

### Indexes

Besides the unique keys, the code has: `Game(season, season_type, week)`,
`Game(start_date)`, `TeamSeasonStat(stat_definition, value)`,
`PlayerSeasonStat(stat_definition, value)`,
`TeamGameStat(team_season, stat_definition)`,
`PlayerGameStat(player_season, stat_definition)` and
`BettingLine(game, fetched_at)`. Polls rely on their unique key
`(season, season_type, week, poll_type)`, which covers lookups by season and
week. Denormalizing `season` onto fact rows to speed up leaderboards is
deferred to E6-07, where it can be measured. (Amended 2026-12-05 to list the
indexes that exist; the original listed `Poll(season, week)` and
`TeamGameStat(stat_definition, value)`, which were not needed.)

### User-owned models

The warehouse is shared reference data and has no owner. Models that a user
owns (rankings, predictive models, picks) are outside this ADR, but they
follow the rule in `docs/accounts.md` from E4-08: an `owner` foreign key with
`on_delete=SET_NULL`, and the name shown through `member_name()`, which
returns "Former member" when the owner is gone. Warehouse foreign keys to
users do not exist, so deleting an account never touches stats.

## Consequences

- E5-03 (`StatDefinition`) must add `is_derived` and map each CFBD
  `(category, statType)` or `statName` to a key. A field with no definition is
  logged, never dropped silently.
- E5-04 creates `TeamSeason` rows, including `classification='other'` rows
  from game payloads, and owns the school-name map used by every later sync.
- E5-05 owns `KickoffChange`, `cancelled` and `missing_from_feed`.
- E5-10 adds `first_seen_at` and `available_from` to `Poll`. E5-11 adds the
  append-only line rule and confirms the spread sign.
- E5-19 owns `RawResponse` and its retention. E5-12 owns the inserted, updated and unchanged
  counters used by every sync.
- E8-04 and E9-04 take on the as-of rules above, each with a no-lookahead test.
- A shared helper for diff-then-upsert should be written once (in E5-04, its
  first user) and reused by every sync.
- Every new model needs a factory under `tests/factories/`, as in
  `docs/testing.md`.
- Float values mean percentages and rates are compared with a tolerance in
  tests, and `value` is never used as a key.

## Validation

A throwaway prototype (not committed) ran on PostgreSQL 16.15 with Django
6.1.4:

- Sending 5,000 unchanged rows through `bulk_create(update_conflicts=True)`
  rewrote all of them (every `xmin` changed).
- Diffing first wrote 0 rows for an unchanged resync, and exactly 2 rows when
  2 values changed.
- Upserting 200,000 narrow rows in batches of 2,000 took about 4 seconds on
  the build container, which is far above what a season needs.

Not validated, and called out for the issues that own them: the live CFBD
response shapes and spread sign (no network access to CFBD from the spike
environment), and the size of compressed raw archives.
