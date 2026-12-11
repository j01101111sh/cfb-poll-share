# 0011. Discussion forum

- Status: Proposed
- Date: 2026-12-11
- Issue: #479
- Deciders: `j01101111sh`

## Context

Members want to talk about college football, rankings and models. The issue asks us to decide who can read and post, how Markdown is made safe under the strict CSP, whether there are notifications, and how the data model and moderation work. The app is self-hosted for a small group, so the design should be small and need no new services.

## Options considered

### Markdown

- A. Add a Markdown library plus an HTML sanitizer. Rich, but two new dependencies that must be kept patched, and a sanitizer is the classic place for XSS bugs.
- B. A small renderer in the repo that escapes all HTML first and builds a fixed set of tags. No new dependency, safe by construction, fewer features.
- C. Plain text only. Safest, but links and code are useful in sports talk.

### Data model

- A. One generic "comment" table shared by the forum and model comments. Couples two features that have different permissions and moderators (model owners moderate their own model).
- B. A dedicated `forum` app with `Category`, `Thread`, `Post` and `PostReport`.

### Reading

- A. Public to anonymous visitors. Needs stronger spam and privacy handling.
- B. Signed-in members only, as the rankings pages.

## Decision

- Markdown: option B, `core.services.markdown_text`. Supported: paragraphs, bold, italic, code, lists, quotes and http(s) links with `rel="nofollow ugc"`. No HTML, images, headings or tables.
- Data model: option B. The opening message is the thread's first post. Authors and linked objects use `SET_NULL` so deleting an account or ranking never removes a conversation (the project's owner rule). Threads may link one ranking, team or game; a ranking is linked only if the poster can open it and is shown only to readers who can.
- Reading and posting need a signed-in account. Staff moderate; there is no per-category moderator role.
- Moderation: lock, hide (soft, reversible) and delete for threads; hide, restore and delete for posts; members report a post once; staff work a queue. Hiding is reversible, deleting is not.
- Spam: a minimum account age and an hourly post limit, both runtime settings; staff are exempt.
- Notifications: none in the first version. They need an unread model and an email story, so they are a follow-up.

## Consequences

- Easy: no new dependencies, services or tables beyond four small ones; reuses the project's rate-limit counter and runtime settings.
- Harder: the Markdown subset is limited, and members cannot edit posts yet. Model comments (#480) are separate models by design and can reuse the Markdown filter.
- Follow-ups: notifications, edit history, forum search, per-category permissions.

## Validation

Unit and view tests cover access (anonymous, member, author, staff), the guards, each moderation action, reports, and that scripts, event handlers and `javascript:` links are escaped.
