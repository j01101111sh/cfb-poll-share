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

## Unverified, and what to record

The fixture `core/tests/fixtures/cfbd/lines_example.json` is hand-written from
`cfbd-python`, not recorded. To replace it, with your own key (each request
counts against the 1,000-a-month free tier, so 3 calls cover this):

```
curl -H "Authorization: Bearer $CFBD_API_KEY" \
  "https://api.collegefootballdata.com/lines?year=2025&seasonType=regular&week=1" > lines_2025_week1.json
curl -H "Authorization: Bearer $CFBD_API_KEY" \
  "https://api.collegefootballdata.com/games?year=2025&seasonType=regular&week=1" > games_2025_week1.json
curl -H "Authorization: Bearer $CFBD_API_KEY" \
  "https://api.collegefootballdata.com/info" > info.json
```

Trim each to a handful of rows, keep CFBD's field names and values exactly, and
leave out the key and headers. Then check:

1. **Spread sign.** Pick a game where the home team is favored and one where the
   away team is. Is `spread` negative for the home favorite, and does
   `formattedSpread` name the same team? If the sign is the other way round,
   the sync will fail with `LineSignMismatchError` on the first run; fix the
   convention in `spread_matches` and the docs together.
2. **Providers.** Is there a `consensus` provider, and what exactly is it
   called (case, spelling)? If not, the median rule is the one in use.
3. **Pick'em.** What do `spread` and `formattedSpread` look like for a game
   with no favorite (`0` and `EVEN`, `PICK`, `Team 0`)? Add the word to
   `_PICK_WORDS` if it is new.
4. **Team names.** `formattedSpread` names a team; is it exactly `homeTeam` or
   `awayTeam`? Names with parentheses or abbreviations (for example
   "Miami (FL)") would be rejected.
5. **Other fields.** Names and types of `overUnder`, `spreadOpen`,
   `overUnderOpen` and the moneylines, and whether nulls appear as `null` or
   are absent.

From the other two recordings, answer the questions earlier syncs left open:

6. **`/games` `status`.** The field name and its values for a cancelled,
   postponed and finished game (`sync_games` reads `status`, `canceled`).
7. **FCS games.** Does `/games` with no `classification` return games with FCS
   teams, and do they carry `homeClassification`/`awayClassification`?
8. **`/info`.** The real field names for calls used and the monthly limit
   (`quota_monitor` assumes some; see `docs/quota-monitoring.md`).
