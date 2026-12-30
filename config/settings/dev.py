"""Settings for local development (``manage.py`` uses these by default)."""

from importlib.util import find_spec

from config.base_url import dev_trusted_origins
from config.log_config import build_logging_config
from config.n_plus_one import with_zeal_middleware
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import (
    ALLOWED_HOSTS,
    APP_BASE_URL,
    CSRF_TRUSTED_ORIGINS,
    DATA_DIR,
    DEBUG_TOOLBAR_REQUESTED,
    GUNICORN_ACCESS_LOG,
    INSTALLED_APPS,
    LOG_FORMAT,
    LOG_LEVEL,
    LOG_LEVEL_OVERRIDES,
    LOG_SQL_REQUESTED,
    LOG_TIME_ZONE,
    MIDDLEWARE,
)

DEBUG = True

# Always serve the usual local names, plus the hosts APP_BASE_URL derives.
# ``.github.dev`` covers every Codespaces forwarded address (``*.app.github.dev``).
ALLOWED_HOSTS = list(
    dict.fromkeys([*ALLOWED_HOSTS, "localhost", "127.0.0.1", "[::1]", ".github.dev"])
)

# Port forwarding (Codespaces, dev containers, tunnels) can present the request as
# localhost over either scheme, so trust those origins too. Dev only: prod keeps
# exactly the origins APP_BASE_URL derives.
CSRF_TRUSTED_ORIGINS = [
    *dev_trusted_origins(CSRF_TRUSTED_ORIGINS, APP_BASE_URL),
    "https://*.github.dev",
]

# Backfill, export and seed commands also write their log to a file per run here
# (see docs/logging.md). Unset in base and prod, which log to the console only.
COMMAND_LOG_DIR = DATA_DIR / "logs"

# LOG_SQL logs every query at DEBUG. An explicit LOG_LEVELS entry for the same
# logger wins. The queries go through the console handler's redaction filters.
LOG_SQL = LOG_SQL_REQUESTED
if LOG_SQL:
    LOGGING = build_logging_config(
        level=LOG_LEVEL,
        json_output=LOG_FORMAT == "json",
        logger_levels={"django.db.backends": "DEBUG", **LOG_LEVEL_OVERRIDES},
        gunicorn_access=GUNICORN_ACCESS_LOG,
        time_zone=LOG_TIME_ZONE,
    )

# django-debug-toolbar (docs/debug-toolbar.md). The package is in a development
# dependency group, and these settings also run one-off commands in the release
# image (seed_dev_data), which lacks it, so check that it can be imported.
DEBUG_TOOLBAR = DEBUG_TOOLBAR_REQUESTED and find_spec("debug_toolbar") is not None
if DEBUG_TOOLBAR:
    INSTALLED_APPS = [*INSTALLED_APPS, "debug_toolbar"]
    # Right after the CSP middleware, so the toolbar's tags carry the request's
    # nonce before the header is written.
    _after_csp = (
        MIDDLEWARE.index("django.middleware.csp.ContentSecurityPolicyMiddleware") + 1
    )
    MIDDLEWARE = [
        *MIDDLEWARE[:_after_csp],
        "debug_toolbar.middleware.DebugToolbarMiddleware",
        *MIDDLEWARE[_after_csp:],
    ]
    DEBUG_TOOLBAR_CONFIG = {
        # The default only allows INTERNAL_IPS, which misses requests arriving
        # through Docker or a forwarded port.
        "SHOW_TOOLBAR_CALLBACK": "config.dev_toolbar.show_toolbar",
        # Start as a small tab, so the panel list does not cover page controls.
        "SHOW_COLLAPSED": True,
    }

# django-zeal warns about N+1 queries in requests and tasks (docs/n-plus-one.md).
# It is in the same development group as the toolbar, so check for it the same way.
if find_spec("zeal") is not None:
    INSTALLED_APPS = [*INSTALLED_APPS, "zeal"]
    MIDDLEWARE = with_zeal_middleware(MIDDLEWARE)
    ZEAL_RAISE = False
