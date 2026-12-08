# Graded game log (E10-03)

`/models/<slug>/games/` lists every pick a model made, with what it knew at
lock time and how it ended. It reads `GradeResult` only (see
`docs/grade-results.md`), so it follows re-grades with no extra step. The model
page links to it once the model has made a pick.

**Graded picks** (paginated, mobile table from E6-05): week, matchup, pick,
predicted margin (home minus away), the lock-time line, the final score, and
text badges for SU correct or wrong, close game and Vegas disagreement. The line
comes from the values copied onto the pick when it locked, never a later sync.

**Not graded** (own table and page): games with no pick, a missed lock or a
void, each with its reason in words. Reasons come from `ExclusionReason`, so a
new reason shows up here without a change.

**Filters** live in the query string: week (season, season type and week),
result (correct or incorrect), close games only, Vegas disagreements only. Only
the week filter narrows the not-graded list, because an excluded game has no
result, closeness or Vegas call to filter on. A stale value is ignored.

**Access:** any signed-in member who may open the model may read its log;
anonymous visitors are sent to sign in. There is no migration.
