# Shareable images (#496)

Three pages offer a picture for a group chat: a ranking's top 10 or top 25, a
model's scorecard, and a playoff bracket. Each page has a "Share as an image"
panel with a preview, **Download SVG** and **Download PNG**.

| Picture | URL | Query |
| ------- | --- | ----- |
| Ranking | `/r/<slug>/image/` | `top=10` or `25`, `week`, `poll`, `download=1` |
| Model scorecard | `/models/<slug>/image/` | `season`, `download=1` |
| Bracket | `/brackets/<slug>/image/` | `download=1` |

## How it works

- The server draws an SVG from the template `core/templates/core/share_card.svg`
  (`core/services/share_card.py`). Every string a person typed is escaped, and
  the picture has no script, style element or link, so it is safe under the
  strict CSP. The response sets `default-src 'none'` and is never cached.
- **PNG is made in the browser.** iMessage, WhatsApp and Discord do not show
  SVG, so `frontend/src/share-image.ts` draws the SVG on a canvas at 2x and
  saves it. No server-side imaging library (Pillow is a dev dependency only)
  and no new runtime dependency. Without JavaScript the PNG button is hidden
  and the SVG link still works.
- No CFBD calls and no migration. Nothing is stored.

## Who can fetch a picture

The same people who can open the page, checked by the same functions
(`require_view`, `require_model_view`, `require_bracket_view`). Anonymous
visitors are sent to sign in, and a ranking hidden by staff answers 403 to
everyone but its owner and staff. A picture never carries more than the page.

The footer names the site. A ranking's permalink is written into the footer
only when the ranking is shared with everyone on the instance, never for a
link-only ranking. Models and brackets carry no link at all.

## Alt text

The preview's `alt` and the SVG's `<desc>` both hold the whole card as text:
the title, then each row. Win and loss on a bracket are words ("Correct",
"Wrong", "Pending"), with colour as a second cue only.

## Not done

- Picture of one team's profile or a head-to-head matchup.
- Download counts toward the export rate limit. Pictures are cheap to draw and
  are not bulk data, so they are not rate limited.
