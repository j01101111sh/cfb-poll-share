# Recorded CFBD responses

Each `.json` file here is the body of one CollegeFootballData API response.
Tests load them by file name without the suffix, through the `cfbd_fixture`
pytest fixture or `core.tests.support.cfbd_fixtures.load_cfbd_fixture`.

## Why the recordings are synthetic

CollegeFootballData's terms do not allow republishing its data as a dataset,
and this repository is public. The recordings here were taken from the real
2025 season (E5-20) but **hold no real records**: the recorder rewrites every
body with `stats/services/cfbd_anonymizer.py` before it writes anything.

- Team, conference, venue, player and bowl names, and every id, are invented.
  A real value always maps to the same invented one, so a team keeps its name
  and id across files.
- Numbers are nudged by a seeded factor. What the code relies on stays true:
  line scores add up to the points, a spread agrees with its `formattedSpread`
  text, poll ranks stay in order, rates stay between 0 and 1.
- Keys, types, nulls, nesting, enumerations (`classification`, provider and
  poll names, stat categories) and the edge cases of the real data are kept:
  Division II and III rows, finished games with no points, roster `year` of 0
  or 2025, the `totalOpportunies` typo key, FBS-only season stats.
- Nothing is random: the output derives from a SHA-256 of a fixed seed and the
  real value, so the same input gives the same file.
- A field the anonymizer has no rule for is hashed, not copied, and a warning is
  logged; add a rule if it matters. After anonymizing, a leak check fails the run
  if any real name it saw is still in the output.

Never commit a raw CFBD response, here or by hand. To anonymize an older raw
recording in a folder, run `manage.py anonymize_cfbd_fixtures --directory <dir>`;
it refuses a folder whose manifest is already marked `"anonymized": true`.

## Recording new responses (E5-20)

`manage.py record_cfbd_fixtures --season 2025` requests every endpoint the
syncs use once (15 CFBD calls, logged in the quota ledger), keeps a small varied
sample of each body, anonymizes it and saves it as `<endpoint>_<what>.json`, and
writes `recorded_manifest.json`. The manifest surveys the whole real body: every
field path, its JSON types and how often it is null. Its value lists are kept
only for vocabulary fields (`classification`, `seasonType`, provider and poll
names and the like), never for names or figures. It holds no key and no headers.

```bash
uv run python manage.py record_cfbd_fixtures --season 2025 --dry-run   # list, 0 calls
uv run python manage.py record_cfbd_fixtures --season 2025             # 15 calls
uv run python manage.py record_cfbd_fixtures --season 2025 --only info,teams
```

The key comes from `CFBD_API_KEY` or the one saved in the admin. Use a finished
season so statuses are final and postseason data exists. Re-running overwrites
the recordings; commit them and the manifest together. Record `teams` in the same
run as the other files (the default) so a team's alternate spellings map to the
same invented team; with `--only`, a name seen only under an alternate spelling
gets its own invented name.
`stats/tests/test_recorded_cfbd_fixtures.py` then runs each parser over them.

## Adding a single recording by hand

1. Prefer `record_cfbd_fixtures --only <name>`. If you must do it by hand, make
   the request once outside the test suite, with your own API key. Each call counts
   against the 1,000-a-month free tier.
2. Trim the body to the few records the test needs, keeping CFBD's field names
   and types exactly, then **anonymize it** (`anonymize_cfbd_fixtures`, or write
   invented values yourself). Never commit the raw body.
3. Save it as `<endpoint>_<what>.json`, for example `games_2025_week1.json`.
4. Never include the API key or any request headers in the file.

## Files

- `games_example.json`: two games in the shape of `GET /games`, with made-up
  teams and IDs. One is finished and one has not been played. It exists to test
  the loader; real client tests should add their own recordings.
- `games_teams_example.json` and `games_players_example.json`: hand-written box
  scores in the shape of `GET /games/teams` and `/games/players` for the
  finished game in `games_example.json`, with one unmapped stat and one game id
  that is not stored. Replace with real recordings.
- `conferences_example.json` and `teams_example.json`: `GET /conferences` and
  `GET /teams?year=` with made-up data, hand-written from the `cfbd-python`
  models rather than recorded from the live API. They include an FCS and a
  Division III team, a team in a conference `/conferences` does not list, and
  logo URLs (one not https). Replace them with a real recording when one is
  taken.
- `roster_example.json`: `GET /roster?year=` with made-up players, hand-written from the `cfbd-python` models. Includes a team named by alternate name, a team with no `TeamSeason`, a transfer (same id on two teams), null jersey/year/position and a row with no id.
- `games_divisions.json`: `GET /games` rows with an FCS opponent and a Division
  III opponent, a placeholder (TBD) kickoff, a time with no offset, a
  `status` of `canceled` and a row without an id. Hand-written from the
  `cfbd-python` models; `status` is unverified against the live API.
- `stats_season_example.json` and `stats_season_advanced_example.json`:
  `GET /stats/season?year=` and `GET /stats/season/advanced?year=` with made-up
  numbers for the example teams, hand-written from the `cfbd-python` models.
  They include an alternate school name, a stat name with no definition, a
  null metric and a team outside FBS/FCS. Replace them with real recordings
  when one is taken.
- `lines_example.json`: `GET /lines?year=&seasonType=` rows with made-up data,
  hand-written from the `cfbd-python` models, not recorded. It has a
  `consensus` provider, a median-only game, a pick'em (`EVEN`), a provider with
  a total but no spread, and a game the games sync has not stored. The spread
  sign convention (negative = home favored) is **unverified**; see
  `docs/betting-lines.md` for exactly what to record.
- `stats_player_season_example.json`: `GET /stats/player/season?year=` with made-up numbers for the `roster_example.json` players, hand-written from the `cfbd-python` models. Includes thousands separators in `stat`, an alternate team name, an unknown `statType`, a null stat, a player with no roster row, a team the player has no roster row for, and a row with no `playerId`. Replace it with a real recording when one is taken.
- `rankings_example.json`: `GET /rankings?year=` with made-up teams, hand-written from the
  `cfbd-python` models. It has AP, Coaches (no team id), an FCS poll to ignore,
  an empty CFP week, an unknown team, and a postseason CFP poll. Poll names are
  unverified against the live API.

## Recorded files (2025 season)

Anonymized responses, trimmed to a varied sample; `recorded_manifest.json`
surveys the shape of the whole real bodies. `conferences`, `teams`, `info`, `games_2025_*`, `lines_2025_*`,
`rankings_2025`, `roster`, `stats_season`, `stats_season_advanced`,
`stats_player_season`, `games_teams_2025_*` and `games_players_2025_week1`.
The `*_example.json` files are hand-written edge cases; they stay for the cases
a finished season does not show (unplayed games, cancellations, duplicates).
