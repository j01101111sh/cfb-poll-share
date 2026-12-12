# Saved leaderboard views

Signed-in members can bookmark a leaderboard's filters and columns under a name, such as "SEC Passing Efficiency", and open it from the account menu. Views are private: nobody else sees them, staff included.

## Saving and opening

- On a team or player leaderboard, open **Columns** and use **Save this view**. It stores the tab, the board's filters (season, position, conference, division, sort, minimum, show all) and the columns on screen.
- The account menu lists the first 10 views by name. **Saved leaderboard views** (`stats:saved-views`, `/leaderboards/views/`) lists all of them and lets you rename or delete each one.
- A member can keep at most 50 views, with unique names (not case sensitive), up to 60 characters.

## How it is stored and read

`stats.SavedLeaderboardView` holds `board`, `category`, `filters` and `columns`. The link is rebuilt each time the view is opened (`stats/services/saved_views.py`), so a saved view never stores a URL. Anything that no longer exists is ignored, as with the default column preference: stat keys that left the tab are dropped, and a tab that is gone opens the board's first tab. Settings are re-checked one by one when saving and when opening.

Saving, renaming and deleting are POST-only. Another member's view returns 404. No CFBD calls are made.
