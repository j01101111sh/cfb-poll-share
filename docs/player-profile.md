# Player profile page (E11-03)

`/players/<pk>/` (`stats:player-profile`, `pk` is the `Player` primary key)
shows one player's season. It is public, reads only the warehouse and never
calls CFBD. It follows the team profile (`docs/team-profile.md`) and reuses its
chart, season links and split tables.

| Query param | Meaning |
| --- | --- |
| `season` | Season year; the player's latest season when missing or unknown |
| `stat` | Stat for the weekly trend; the first counting stat of the position when missing or unknown |

A player with two rows in one season (a transfer) shows the later row.

## Which stats

The position picks the stats: `get_player_tab(None, position)` returns the
leaderboard tab the position starts on (a quarterback gets passing, a safety
defense), and every stat of that tab gets a bar. An unlisted position gets the
passing tab.

## Sections

- **Header:** position, team (linked to its profile), class year and jersey.
- **Percentile bars:** each stat the player has a value for, against the
  position-group cohort (`POSITION_GROUPS`), or all FBS players when the
  position has no group. A longer bar is always better.
- **Qualifiers:** a stat with a minimum sample (`qualifiers.resolve_qualifier`,
  scaled to the games played so far) is only ranked among players who meet it,
  through the `qualifier` argument of `stat_percentile`. A player below the
  minimum has no bar: the stat is greyed out with "Needs 100 pass attempts; has
  40." A player outside FBS is greyed out with "No FBS cohort".
- **Weekly trend, game log, splits:** `player_trends`, `load_player_log` and
  `player_splits` over the position's counting stats. Rates (`is_rate`) and
  season longs (`*_long`) are left out because an average of per-game rates or
  longs means nothing. A stat the player did not record in a game counts as 0.
  The log and splits show the first four counting stats; the trend can show any.

Games are counted as of now (`counted_games`), so a result appears only after
kickoff; there is no lookahead.

## Cost

Each qualified bar is 4 queries plus about 3 shared ones; the log, splits and
trend are 4 each. The page is a few dozen queries for a full tab.
