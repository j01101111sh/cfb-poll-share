# Site icons and web app manifest

The mark is a field-goal upright with a ball between the posts: a neutral
football symbol that belongs to the product, not to a team.

| File (`static/icons/`) | Used for |
| --- | --- |
| `icon.svg` | Main site tab icon: dark blue tile. This is the source of truth. |
| `icon-admin.svg` | Django admin tab icon: red tile, linked from `admin/base_site.html`. |
| `docs/_static/icon.svg` | Docs site tab icon: light blue tile, set as `html_favicon` in `docs/conf.py`. |
| `favicon.ico` (16, 32, 48 px) | Fallback tab icon, also served at `/favicon.ico` so browsers that ask for it never get a 404. |
| `apple-touch-icon.png` (180 px) | iOS home screen. |
| `icon-192.png`, `icon-512.png`, `icon-maskable-512.png` | Web app manifest. The maskable one keeps the mark inside the safe zone. |

The three sites use different tile colours so their tabs are easy to tell apart. The tiles keep the same colour in light and dark browser themes, so the three never look alike.

`base.html` links them with `{% static %}`. `/site.webmanifest` is built by
`core.services.web_manifest` from the `SITE_NAME` setting. Its theme and
background colours are the light values of `--color-brand` and `--color-canvas`
in `frontend/src/styles/main.css`; update both if the tokens change.

## Regenerating the PNG and ICO files

Pillow cannot read SVG, so `scripts/generate_icons.py` redraws the same 64x64
geometry in the light-theme colours:

```sh
uv run python scripts/generate_icons.py
```

If you change `icon.svg`, change the script to match and rerun it. The
setup redirect (`accounts.middleware.setup_redirect`) lets `/favicon.ico` and
`/site.webmanifest` through, so the first-admin page shows its icon too.
