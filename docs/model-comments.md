# Model comments

Signed-in members can comment on a predictive model's page, so owners get feedback on how a model performs and how it could improve.

## What a comment is

- Comments sit beside a model and are never part of it. A locked model stays locked, and comments never feed a pick, so the no-lookahead rule is unaffected.
- Any signed-in member who can open the model page can comment, locked or not. Anonymous visitors cannot see or write comments.
- Comments are plain text, up to 2,000 characters, shown with line breaks. Any HTML is escaped.
- A comment can have replies from any member. Replies go one level deep.

## Owner and staff controls

- The model's owner can turn comments off or on from the Comments section on the model page's Activity tab. Turning them off keeps the existing comments and stops new ones. This works on a locked model, because it is not one of the frozen fields.
- The owner and staff can **hide** a comment (it stays in the database, and only they still see it, marked Hidden), show it again, or **delete** it with its replies. Writing a comment gives no moderation rights.
- Any member can **report** a comment, once each. The owner and staff see the report count on the comment. Staff can also work from the Django admin.

## Limits

A member can post 10 comments in 10 minutes. Beyond that, comments are refused until the window ends (`COMMENT_LIMIT` in `predictions/services/comments.py`; the counters live in the cache like the sign-in limits).

## Not built

- Notifications to the owner (in-app or email) when someone comments.
- Pointing a comment at a version, game or pick.
- Markdown. The forum has a safe renderer in `core`; comments can adopt it later.
