# Game page

`/games/<pk>/` (`stats:game-page`, `pk` is the `Game` primary key) shows one
game. It reads only the warehouse and never calls CFBD.

- **Header:** season and week (or "Postseason"), kickoff date and time in UTC
  (date only when `start_time_tbd`), neutral-site and conference-game notes.
- **Sides:** away and home team with logo, conference, link to the team
  profile and points. The side with more points is highlighted once both
  scores are in.
- **Status:** Cancelled, Final, Scheduled, or "Not in the latest schedule"
  (`missing_from_feed`). Cancelled wins over the others.
- **Forum threads:** the game's threads that the viewer may open, newest first
  (`forum.services.queries.game_threads`, at most 20), and a "Discuss in the
  forum" button that prefills a new thread with `?game=<pk>`. Anonymous
  visitors see the game but are told to sign in for threads; hidden threads
  are staff-only, as everywhere in the forum.

The page is public. Nothing links to it yet except the forum thread page
(#544); stats, picks and linking from schedules and logs are follow-ups.
