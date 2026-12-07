# Betting lines (E5-11)

`stats.services.sync_lines.sync_lines` is registered as the `lines` resource and
runs after `games`. It follows ADR 0005: `BettingLine` is append-only.

## Storage

`BettingLine(game, provider, fetched_at)` holds `spread`, `spread_open`,
`total`, `total_open`, `home_moneyline` and `away_moneyline`, all nullable, and
the `SyncRun` that fetched it. Each fetch is stamped with the time of the sync.
A new row is written only when a number differs from that provider's latest
stored row for the game, so a stable line adds nothing. Rows are never edited
or deleted, so E8-04 can ask for the line as of a lock time.

## Sign convention

`spread` is from the **home** team's perspective, as bettors write it:

| Spread | Meaning |
| --- | --- |
| `-7.5` | Home team is favored by 7.5 |
| `+7.5` | Away team is favored by 7.5 |
| `0` | No favorite (pick'em) |

`spread_open` uses the same sign. CFBD documents `spread` this way; the sync
does not trust that blindly. CFBD's `formattedSpread` names the favorite
("Home State -7.5"), and `spread_matches` checks every row against it.

A row that disagrees (or whose team name is neither side) is **not stored**,
is logged at error level, and makes the run fail with `LineSignMismatchError`
after the valid rows are saved. A spread with no `formattedSpread` is stored
with a warning, since its sign cannot be checked.

## Reading lines

`stats.services.betting_lines` is the only reader E8 and E9 should use:

- `lines_as_of(game, as_of)`: each provider's latest row with
  `fetched_at <= as_of`.
- `consensus_line(game, as_of)`: the provider named `consensus` if it has a
  row, otherwise the median across providers, computed per field and ignoring
  providers with no value (mean of the middle two when the count is even).
- `favorite_for(spread)`: `HOME` for a negative spread, `AWAY` for a positive
  one, `None` for 0 or no spread.

The rule is a query, not a stored flag, so it can change without a migration.
There is no lookahead: nothing fetched after `as_of` is ever read.

## CFBD calls (quota-impact)

Two per full-season run (`/lines?year=&seasonType=regular` and `postseason`),
one per week-narrowed run (`/lines?year=&seasonType=regular&week=`). The
resource is not essential, so the budget guard pauses it at the pause
threshold. Page requests never call CFBD.

A run every day of a 15-week regular season with the week narrowed is about
30 calls a month; a daily full-season run is about 60. E5-14 decides the real
schedule and owns that total.

## Verified against a recording

`lines_2025_regular.json` and `lines_2025_postseason.json` are real. Every
recorded line passes `spread_matches`, which `test_spread_is_from_the_home_perspective`
checks:

1. **Spread sign.** `spread` is from the home team's side: negative means the
   home team is favored. `formattedSpread` names the favorite with a positive
   number after a minus, for example `Kennesaw State -3.0` with the home team
   Jacksonville State has `spread` 3. This is the convention the code assumes.
2. **Providers.** `Bovada`, `DraftKings` and `ESPN Bet`. There is no
   `consensus` provider, so the median rule is the one in use.
3. **Team names.** `formattedSpread` uses `homeTeam` or `awayTeam` exactly;
   nothing was rejected.
4. **Other fields.** `overUnder`, `spreadOpen`, `overUnderOpen`,
   `homeMoneyline` and `awayMoneyline` are numbers or `null`; a missing
   `spread` is `null`.
5. Lines come per game with `homeClassification`/`awayClassification`, so FCS
   games carry lines too.

Still unrecorded: what a pick'em (no favorite) looks like. None of the sampled
lines had a spread of 0, so `_PICK_WORDS` is a guess.
