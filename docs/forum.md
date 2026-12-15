# Forum

A discussion forum at `/forum/` for signed-in members. Decisions are in [ADR 0011](adr/0011-discussion-forum.md).

Replies to your thread and reports (for staff) show up as [notifications](notifications.md).

## What members can do

- Browse categories (Announcements, General, Rankings, Predictive models and Site feedback are created at startup; staff add, rename and reorder them in the admin).
- Start a thread and reply. Posts are Markdown, rendered by the safe subset described in [member-written Markdown](markdown-text.md).
- Attach a thread to a ranking (paste its link), a team, or a game. The ranking page and team profile have a "Discuss in the forum" button that prefills this. A ranking the reader cannot open is never shown as a link.
- Edit your own post with the Edit button, for `FORUM_EDIT_WINDOW_MINUTES` (30) after sending it. An edited post shows "edited". Staff can open its history and see every earlier version. Staff cannot edit other people's posts, and nobody can edit a hidden post or one in a locked thread.
- Report a post (once per post, not your own). Staff see open reports at `/forum/reports/` and can hide the post or dismiss the report.

Anonymous visitors are sent to the sign-in page, as on the rankings pages. A deleted account's threads and posts stay and show "Former member".

## Moderation

Staff (`is_staff`) can, on any thread: lock (no replies) or unlock, hide or restore (members get a 404, staff still see it), and delete. On any post they can hide (members see "removed by staff"), restore or delete. The opening post cannot be deleted alone; delete the thread. Hiding a post settles its open reports. Each action is logged with the staff member's id. Authors have no moderation rights over their own threads.

## Spam guards

| Setting | Default | Meaning |
| --- | --- | --- |
| `FORUM_MIN_ACCOUNT_AGE_MINUTES` | `10` (`0` on the `friends` profile) | How old an account must be to post. `0` turns it off. |
| `FORUM_MAX_POSTS_PER_HOUR` | `10` | Threads plus replies per member per hour (cache-backed counter). |
| `FORUM_EDIT_WINDOW_MINUTES` | `30` | How long after posting the author may edit. `0` means no limit. |

Staff skip both guards. Reading is never limited. Both are runtime settings; see [runtime settings](runtime-settings.md).

## Search

`/forum/search/?q=` (the box on the forum home) finds threads whose title or any post contains every word typed (case-insensitive, at least two characters). It reuses the visibility rules: hidden threads and hidden post text only match for staff. It uses `icontains`, which is plenty at this scale; no index or migration.

## Category permissions

Each category has an **access** level, set by staff in the admin (Forum > Categories):

| Access | Members | Staff |
| --- | --- | --- |
| Open (default) | Read, start threads, reply | Everything |
| Read-only | Read only. No new threads or replies, and old posts cannot be edited. Good for announcements. | Post and reply |
| Staff only | Cannot see it: the category and its threads are missing from the forum home, lists, search, game pages and links (404) | Read and post |

Existing categories stay open. Changing a category's level takes effect at once for its existing threads. Moderation (lock, hide, delete, reports) is unchanged and still staff-only. There is no per-category moderator role.

## Not built yet

Per-category moderators and other roles. See the ADR.

## For developers

The `forum` app follows the usual layout. Every permission rule is in `forum/services/access.py` and every staff action in `forum/services/moderation.py`, which checks the actor itself; views never decide who may do what.
