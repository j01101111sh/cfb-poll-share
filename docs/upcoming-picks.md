# Upcoming picks (E8-08)

`/models/<slug>/picks/` shows what a model has committed to and when the rest
will lock. Anyone who may open the model may read it (sign-in required).

- **Locked** rows come from the stored `Pick` (never recomputed) and show a lock
  icon and the time the pick was made.
- **Provisional** rows are today's forecast for tracked games of the next week
  that have not locked yet (`preview_picks`), with the instant the lock window
  closes and a countdown (`timeuntil`, rendered on the server, no JavaScript).
  Nothing provisional is stored.
- A game whose lock was missed shows "Missed lock" and is not graded. Voided
  picks are not shown. Retired models have no provisional rows.
- Times are stored in UTC and shown in the member's time zone
  (`UserTimeZoneMiddleware`), with the zone abbreviation.

`services/upcoming_picks.upcoming_picks(model, now=)` builds the rows. The
template partial is `predictions/_upcoming_picks.html#upcoming_picks`; include
it with an `upcoming` context value. The model scorecard (E10-01) reuses it.
There is no migration.
