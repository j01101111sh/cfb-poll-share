# Stat explorer

`/stat/<stat key>/` (#601) shows what one team stat looks like before you rank
on it. It is linked from the ranking builder (each stat's name in the weights
list and an **About** link beside each stat in the picker, both opening in a new
tab so the recipe in progress is kept) and from the stat names on a ranking's
page.

Query parameters: `season` (default the current season), `cohort` (`fbs` or
`fbs_fcs`) and `week` (rank the teams as of that regular-season week, from box
scores; blank means season to date).

## What it shows

- **Coverage and spread:** teams with a value out of the cohort, lowest,
  median, mean and highest.
- **Distribution:** a ten-bar histogram, with the same numbers in a table.
- **Best and worst teams:** the top and bottom ten, in the stat's own direction
  (rank 1 is best).
- **Agreement with the polls:** the rank correlation of the stat's order with
  AP, Coaches and CFP, using the latest poll release (or the one at or before the
  as-of week).
- **Stats that move with it:** the five strongest positive and negative Pearson
  correlations with other rankable stats, using the same helper as the stat
  warnings (`rankings/services/stat_checks.py`).

## Limits

- As-of weeks only work for stats with a game-level source; others show a
  message.
- The page needs a signed-in member and reads only the local warehouse. No CFBD
  calls. The numbers are cached for five minutes, keyed by the latest sync run.
- The correlation list reads every rankable stat's matrix once, so a first view
  of a season takes longer than later ones.
