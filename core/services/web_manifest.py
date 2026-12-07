"""Build the web app manifest that lets a phone add the site to its home screen."""

from django.templatetags.static import static

# Light-theme values of --color-brand and --color-canvas in
# frontend/src/styles/main.css. A manifest cannot read CSS variables, and it has
# one theme_color, so the light values are used.
THEME_COLOR = "#0b4c92"
BACKGROUND_COLOR = "#f9fafb"

# Names are short enough for a home-screen label; the name is cut if needed.
SHORT_NAME_LIMIT = 12


def build_web_manifest(site_name: str, start_url: str) -> dict[str, object]:
    """Return the manifest for ``site_name`` as a JSON-serializable dict."""
    return {
        "name": site_name,
        "short_name": site_name[:SHORT_NAME_LIMIT].rstrip(),
        "start_url": start_url,
        "display": "standalone",
        "theme_color": THEME_COLOR,
        "background_color": BACKGROUND_COLOR,
        "icons": [
            {
                "src": static("icons/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-maskable-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
