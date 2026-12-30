"""Settings shared by every environment.

Every value that varies between environments is read through ``config.env.env``,
which registers it for the configuration reference. Environment modules (``dev``,
``test``, ``prod``) import everything from here and override what they need.
"""

from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from config.base_url import BASE_URL_SCHEMES, DEFAULT_BASE_URL, derive_site_security
from config.csp import csp_settings
from config.database import POSTGRES_SCHEMES, database_from_url
from config.env import env
from config.hardening import (
    DEFAULT_ADMIN_URL_PATH,
    MIN_PASSWORD_LENGTH,
    derive_transport_hardening,
    normalise_admin_url_path,
)
from config.log_config import (
    build_logging_config,
    parse_log_format,
    parse_log_level,
    parse_logger_levels,
)
from config.mail import mailers_from_url
from config.runtime_settings import DEFAULT_TIME_ZONE, register_runtime_settings
from config.secret_keys import (
    DATA_DIR_DESCRIPTION,
    DEFAULT_DATA_DIR,
    load_persisted_keys,
)

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# A local .env file is a development convenience. Real environment variables
# always win, and an empty value still counts as set (and therefore missing).
load_dotenv(BASE_DIR / ".env", override=False)

DATA_DIR = Path(
    env.get_str(
        "DATA_DIR",
        default=DEFAULT_DATA_DIR,
        description=DATA_DIR_DESCRIPTION,
    )
)

# Keys the container entrypoint generated on first run (E3-02) live in DATA_DIR.
# Export them before they are read, so commands run outside the entrypoint
# (`docker compose exec web python manage.py ...`) use the same keys. A set
# environment variable always wins. See config/secret_keys.py.
load_persisted_keys(DATA_DIR)

SECRET_KEY = env.get_str(
    "SECRET_KEY",
    default="django-insecure-dev-only-change-me",
    description="Django secret key used for signing. Required in production; "
    "when unset, the container generates one on first start and keeps it in "
    "DATA_DIR. Changing it logs everyone out.",
    required_in_prod=True,
    secret=True,
)

# Encrypts secrets stored in the database, such as the CFBD key (E12-02). Like
# SECRET_KEY it is generated into DATA_DIR on first start when unset. Losing or
# changing it makes those stored values unreadable.
FIELD_ENCRYPTION_KEY = env.get_str(
    "FIELD_ENCRYPTION_KEY",
    default="",
    description="Key that encrypts secrets stored in the database. When unset, "
    "the container generates one on first start and keeps it in DATA_DIR. "
    "Losing it makes those stored secrets unreadable.",
    secret=True,
)

DEBUG = False


# Host, CSRF and proxy settings
# Everything here follows from APP_BASE_URL (E3-01); see docs/base-url.md.

APP_BASE_URL = env.get_url(
    "APP_BASE_URL",
    default=DEFAULT_BASE_URL,
    description="The address people use to reach the site, such as "
    "http://192.168.1.20:8000 or https://cfb.example.ts.net. Host, CSRF, cookie "
    "and proxy settings follow from it. No sub-path. Required in production.",
    schemes=BASE_URL_SCHEMES,
    required_in_prod=True,
)

EXTRA_ALLOWED_HOSTS = env.get_list(
    "EXTRA_ALLOWED_HOSTS",
    default=[],
    description="Comma-separated extra host names or IPs (optionally with a "
    "port) that also reach the site, such as a LAN IP next to a Tailscale name.",
)

TRUST_PROXY_HEADERS = env.get_bool(
    "TRUST_PROXY_HEADERS",
    default=True,
    description="With an https APP_BASE_URL, trust X-Forwarded-Proto from the "
    "reverse proxy. Set false only when the app terminates TLS itself.",
)

# Read under a private name: the Django setting of the same name is derived
# below, because an http base URL must never send HSTS.
_hsts_seconds = env.get_int(
    "SECURE_HSTS_SECONDS",
    default=0,
    description="Seconds browsers should insist on HTTPS (HSTS). 0 leaves it "
    "off. Only valid with an https APP_BASE_URL; hard to undo once sent.",
)

_site_security = derive_site_security(
    APP_BASE_URL,
    extra_hosts=EXTRA_ALLOWED_HOSTS,
    trust_proxy_headers=TRUST_PROXY_HEADERS,
    hsts_seconds=_hsts_seconds,
)

ALLOWED_HOSTS: list[str] = _site_security.allowed_hosts
CSRF_TRUSTED_ORIGINS: list[str] = _site_security.csrf_trusted_origins
SECURE_PROXY_SSL_HEADER = _site_security.secure_proxy_ssl_header
SESSION_COOKIE_SECURE = _site_security.session_cookie_secure
CSRF_COOKIE_SECURE = _site_security.csrf_cookie_secure
SECURE_HSTS_SECONDS = _site_security.secure_hsts_seconds

# Opt-in HTTPS extras (E3-04). Off by default because each is hard to undo or
# depends on the proxy; docs/security.md says when to turn them on.
_transport = derive_transport_hardening(
    secure=_site_security.session_cookie_secure,
    hsts_seconds=SECURE_HSTS_SECONDS,
    include_subdomains=env.get_bool(
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        default=False,
        description="Apply HSTS to every subdomain of the site's host as well. "
        "Needs SECURE_HSTS_SECONDS. Only when all subdomains serve HTTPS.",
    ),
    preload=env.get_bool(
        "SECURE_HSTS_PRELOAD",
        default=False,
        description="Ask browsers to ship the host in their built-in HSTS list. "
        "Needs SECURE_HSTS_INCLUDE_SUBDOMAINS. Very hard to undo.",
    ),
    ssl_redirect=env.get_bool(
        "SECURE_SSL_REDIRECT",
        default=False,
        description="Redirect plain-HTTP requests to HTTPS inside the app. "
        "Leave off when the reverse proxy already does it. Needs an https "
        "APP_BASE_URL.",
    ),
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = _transport.secure_hsts_include_subdomains
SECURE_HSTS_PRELOAD = _transport.secure_hsts_preload
SECURE_SSL_REDIRECT = _transport.secure_ssl_redirect

# Response headers. Django's defaults already match, but they are spelled out
# so a change in Django's defaults cannot loosen them unnoticed (docs/security.md).
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# Where the Django admin is served. A non-default path keeps scanners that probe
# /admin/ away from the login form; it is not a substitute for a strong password.
ADMIN_URL_PATH = normalise_admin_url_path(
    env.get_str(
        "ADMIN_URL_PATH",
        default=DEFAULT_ADMIN_URL_PATH,
        description="URL path the Django admin is served under, such as "
        "manage-7f3k/. Letters, digits, hyphens and underscores.",
    )
)


# Sign-in and password reset (E4-02); see docs/accounts.md

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "accounts:login"

# A password reset link, whether made by staff or emailed, works once and
# expires after this many seconds.
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24

LOGIN_MAX_FAILURES_PER_USERNAME = env.get_int(
    "LOGIN_MAX_FAILURES_PER_USERNAME",
    default=5,
    description="Failed sign-ins allowed per username within the window before "
    "that username is locked out. Counted whether or not the username exists.",
)
LOGIN_MAX_FAILURES_PER_IP = env.get_int(
    "LOGIN_MAX_FAILURES_PER_IP",
    default=20,
    description="Failed sign-ins allowed per client IP address within the window.",
)
LOGIN_FAILURE_WINDOW_SECONDS = env.get_int(
    "LOGIN_FAILURE_WINDOW_SECONDS",
    default=900,
    description="Length in seconds of the failed sign-in counting window, and "
    "so of a lockout.",
)
TRUSTED_PROXY_HOPS = env.get_int(
    "TRUSTED_PROXY_HOPS",
    default=0,
    description="Number of reverse proxies in front of the app that append to "
    "X-Forwarded-For. 0 uses the connecting address. Set it so sign-in limits "
    "count real clients, not the proxy; never set it higher than the truth.",
)


# First admin (E4-03); see docs/accounts.md

ADMIN_USERNAME = env.get_str(
    "ADMIN_USERNAME",
    default="",
    description="Username of the first admin. With ADMIN_PASSWORD, the admin is "
    "created at startup if no admin exists. Leave both empty to use the setup "
    "token printed to the container log instead.",
)
ADMIN_PASSWORD = env.get_str(
    "ADMIN_PASSWORD",
    default="",
    description="Password of the first admin, used once to create the account. "
    "Later starts never change an existing password. Remove it after first start.",
    secret=True,
)
SETUP_TOKEN_FILE = env.get_bool(
    "SETUP_TOKEN_FILE",
    default=True,
    description="Also save the first-admin setup token to DATA_DIR/setup_token "
    "(mode 0600) so it can be read without the console log. The file is deleted "
    "once an admin exists. Set false to keep the token out of the volume.",
)


# Content Security Policy
# https://docs.djangoproject.com/en/6.1/ref/csp/ and docs/csp.md

CSP_REPORT_ONLY = env.get_bool(
    "CSP_REPORT_ONLY",
    default=False,
    description="Send the Content Security Policy as report-only, so browsers "
    "log violations instead of blocking them. For troubleshooting only.",
)

SECURE_CSP, SECURE_CSP_REPORT_ONLY = csp_settings(report_only=CSP_REPORT_ONLY)


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Trigram search and GIN indexes (E11-06)
    "django.contrib.postgres",
    # Third-party apps
    "django_tasks_db",
    # Domain apps
    "core",
    "accounts",
    "stats",
    "rankings",
    "predictions",
    "forum",
]

# Django's own apps and the task queue get one migration each, kept in this project.
# Upstream migrations are ignored, so fold them in on upgrade (docs/migrations.md).
MIGRATION_MODULES = {
    app: f"core.upstream_migrations.{app}.migrations"
    for app in ("admin", "auth", "contenttypes", "django_tasks_database")
}

# Set before the first migration, because Django cannot swap it afterwards.
# Refer to it through this setting or get_user_model(), never auth.User.
AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    # First, so every later layer logs with the request's id.
    "core.middleware.request_id.RequestIdMiddleware",
    # Second, so probes skip host validation, sessions and auth (see the class).
    "core.middleware.health_checks.HealthCheckMiddleware",
    # Logs a summary line for slow requests and 5xx responses (see the class).
    "core.middleware.request_summary.RequestSummaryMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Serves collected static files straight after the security headers are set.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Sets the CSP header on every page (see config/csp.py and docs/csp.md).
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # After auth, so a signed-in member sees times in their own zone.
    "accounts.middleware.user_time_zone.UserTimeZoneMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Returns 404 for the pages of a feature an admin switched off.
    "core.middleware.feature_gate.FeatureGateMiddleware",
    # Last, so everything above (CSP, sessions) has run on the redirect too.
    "accounts.middleware.setup_redirect.SetupRedirectMiddleware",
]

ROOT_URLCONF = "config.urls"

# Typed loosely so environment modules can override single options.
TEMPLATES: list[dict[str, Any]] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # core's templates are searched before the admin's, so core can
        # override admin/base_site.html (version footer).
        "DIRS": [BASE_DIR / "core" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Puts the per-request CSP nonce in templates as `csp_nonce`.
                "django.template.context_processors.csp",
                # Site name and primary navigation for the base layout.
                "core.context_processors.layout.layout",
                # Unread notification count for the header bell.
                "accounts.context_processors.notifications.notifications",
                # Running version and commit for the footer and admin.
                "core.context_processors.build.build",
                # The signed-in member's saved leaderboard views for the menu.
                "stats.context_processors.saved_views.saved_view_links",
                # Lets templates hide season filters when one season is loaded.
                "stats.context_processors.seasons.season_filters",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases

DATABASE_URL = env.get_url(
    "DATABASE_URL",
    default="postgres://postgres:postgres@localhost:5432/cfb",
    description="PostgreSQL connection URL, for example "
    "postgres://user:password@host:5432/name. Required in production.",
    schemes=POSTGRES_SCHEMES,
    required_in_prod=True,
    secret=True,
)

DATABASE_CONN_MAX_AGE = env.get_int(
    "DATABASE_CONN_MAX_AGE",
    default=60,
    description="Seconds to keep a database connection open between requests. "
    "0 closes it after each request.",
)

DATABASES = {
    "default": database_from_url(DATABASE_URL, conn_max_age=DATABASE_CONN_MAX_AGE),
}

DB_WAIT_SECONDS = env.get_int(
    "DB_WAIT_SECONDS",
    default=60,
    description="Seconds a container waits for PostgreSQL at startup before it "
    "exits with an error.",
)


# Container startup
# The entrypoint runs these after migrating, in order, under the same advisory
# lock (see docs/docker.md). Each is a dotted path to a callable that takes no
# arguments and must be idempotent, because it runs on every container start.
# Order: StatDefinition seed (E5-03), then admin bootstrap (E4-03). The secret
# key hook (E3-02) runs before Django loads, so it lives in
# config.entrypoint.PRE_SETUP_HOOKS instead.
STARTUP_HOOKS: list[str] = [
    # Upserts the stat definitions from stats/data/stat_definitions.json.
    "stats.services.seed_stat_definitions.seed_stat_definitions",
    # Creates the first admin from ADMIN_USERNAME/ADMIN_PASSWORD, or prints a
    # setup token to stderr.
    "accounts.services.bootstrap.bootstrap_admin",
    # Creates the default forum categories that are missing; never edits any.
    "forum.services.categories.seed_categories",
]


# Cache
# https://docs.djangoproject.com/en/6.1/topics/cache/#redis

REDIS_URL = env.get_url(
    "REDIS_URL",
    default="redis://localhost:6379/0",
    description="Redis connection URL for the cache. Required in production.",
    schemes={"redis", "rediss"},
    required_in_prod=True,
    secret=True,
)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    },
}


# Background tasks
# https://docs.djangoproject.com/en/6.1/topics/tasks/ and docs/adr/0003

# Queues: `sync` for CFBD syncs, `locks` for per-game lock follow-up work, and
# `default` for everything else. The worker serves all of them.
TASK_QUEUES: list[str] = ["default", "sync", "locks"]

TASKS = {
    "default": {
        "BACKEND": "django_tasks_db.DatabaseBackend",
        "QUEUES": TASK_QUEUES,
    },
}

SCHEDULER_TICK_SECONDS = env.get_int(
    "SCHEDULER_TICK_SECONDS",
    default=5,
    description="Seconds the scheduler waits between checks for due recurring jobs.",
)

LOCK_SWEEP_INTERVAL_MINUTES = env.get_int(
    "LOCK_SWEEP_INTERVAL_MINUTES",
    default=5,
    description="Minutes between sweeps that lock picks for games about to kick "
    "off. Shorter sweeps lock closer to the window opening; each sweep reads "
    "only the database. The scheduler picks up a changed value on restart.",
)

WORKER_HEARTBEAT_SECONDS = env.get_int(
    "WORKER_HEARTBEAT_SECONDS",
    default=60,
    description="Seconds between worker heartbeat tasks, which readiness checks "
    "use to tell that a worker is alive.",
)

WORKER_HEARTBEAT_MAX_AGE_SECONDS = env.get_int(
    "WORKER_HEARTBEAT_MAX_AGE_SECONDS",
    default=180,
    description="Seconds after the last worker heartbeat before /readyz reports "
    "the worker as down. Keep it a few times WORKER_HEARTBEAT_SECONDS.",
)

# A task still RUNNING after its queue's timeout is treated as lost (its worker
# was killed) and marked FAILED. Keep each above the longest task on the queue.
TASK_RUNNING_TIMEOUT_MINUTES: dict[str, int] = {
    "default": env.get_int(
        "TASK_TIMEOUT_DEFAULT_MINUTES",
        default=30,
        description="Minutes after which a task on the default queue that is "
        "still running is marked failed.",
    ),
    "sync": env.get_int(
        "TASK_TIMEOUT_SYNC_MINUTES",
        default=180,
        description="Minutes after which a CFBD sync task that is still running "
        "is marked failed.",
    ),
    "locks": env.get_int(
        "TASK_TIMEOUT_LOCKS_MINUTES",
        default=15,
        description="Minutes after which a game lock task that is still running "
        "is marked failed.",
    ),
}

TASK_RESULTS_KEEP_DAYS = env.get_int(
    "TASK_RESULTS_KEEP_DAYS",
    default=14,
    description="Days to keep successful task results before the nightly prune.",
)

TASK_FAILED_RESULTS_KEEP_DAYS = env.get_int(
    "TASK_FAILED_RESULTS_KEEP_DAYS",
    default=30,
    description="Days to keep failed task results before the nightly prune.",
)


# CollegeFootballData client (the key itself is a runtime setting, CFBD_API_KEY)

CFBD_BASE_URL = env.get_url(
    "CFBD_BASE_URL",
    default="https://api.collegefootballdata.com",
    description="Base URL of the CollegeFootballData API. Change it only to "
    "point the client at a mirror or a test double.",
    schemes={"http", "https"},
)

CFBD_TIMEOUT_SECONDS = env.get_int(
    "CFBD_TIMEOUT_SECONDS",
    default=30,
    description="Seconds the CFBD client waits for a response before it counts "
    "as a network error and is retried.",
)

CFBD_MAX_RETRIES = env.get_int(
    "CFBD_MAX_RETRIES",
    default=3,
    description="Retries after a 5xx response or network error on one CFBD "
    "request. Every attempt counts against the monthly quota. A 429 is never "
    "retried.",
)

CFBD_RETRY_BACKOFF_SECONDS = env.get_int(
    "CFBD_RETRY_BACKOFF_SECONDS",
    default=2,
    description="Seconds before the first CFBD retry. Each later retry waits "
    "twice as long as the one before.",
)


# Password validation
# https://docs.djangoproject.com/en/6.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": MIN_PASSWORD_LENGTH},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/

LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/

STATIC_URL = "static/"

# `npm run build` writes hashed bundles to static/dist/ (see vite.config.ts).
STATICFILES_DIRS = [BASE_DIR / "static"]

# `collectstatic` gathers every static file here; the Docker image runs it at
# build time and WhiteNoise serves the result (see docs/docker.md).
STATIC_ROOT = BASE_DIR / "staticfiles"

# Downloaded team logos live here, on the persistent data volume, and are served
# by stats.views.team_logo so the CSP's `img-src 'self'` stays strict.
MEDIA_ROOT = DATA_DIR / "media"

# Vite's manifest, read by the `frontend` template tags to find hashed files.
# A relative path is resolved against BASE_DIR; an absolute one replaces it.
FRONTEND_MANIFEST_PATH = BASE_DIR / env.get_str(
    "FRONTEND_MANIFEST_PATH",
    default="static/dist/manifest.json",
    description="Path of the Vite manifest that the frontend template tags read, "
    "relative to the project root unless absolute.",
)


# Site
# The product's display name lives here only; no code or module names it.

SITE_NAME = env.get_str(
    "SITE_NAME",
    default="CFB Poll Share",
    description="Display name shown in the page header and title.",
)

DOCS_URL = env.get_str(
    "DOCS_URL",
    default="https://j01101111sh.github.io/cfb-poll-share/",
    description="Address of the documentation site that the Help link points to. "
    "Leave empty to hide the link.",
)


# Runtime settings
# Environment variables that override settings an admin can change without a
# restart (E3-05). Registered here so they are documented and checked at startup;
# core.services.runtime_settings resolves them. See docs/runtime-settings.md.

register_runtime_settings(env)


# Build identity
# The Docker image bakes these in at build time (see the Dockerfile and
# docs/docker.md); outside an image they keep their defaults.

APP_VERSION = env.get_str(
    "APP_VERSION",
    default="dev",
    description="Release version of the running image, such as 1.2.3 or edge. "
    "Set by the image build, not by hosts.",
)

APP_COMMIT = env.get_str(
    "APP_COMMIT",
    default="",
    description="Full git commit the running image was built from. "
    "Set by the image build, not by hosts.",
)


# Web server
# Gunicorn reads this through config/gunicorn.py; it lives here so the
# variable is registered and documented with every other setting.

WEB_CONCURRENCY = env.get_int(
    "WEB_CONCURRENCY",
    default=2,
    description="Number of Gunicorn worker processes for the web role.",
)


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration

# Email is optional. With no EMAIL_URL, mail goes to the console log and the
# "forgot your password?" flow stays off; staff hand out reset links instead.
EMAIL_URL = env.get_str(
    "EMAIL_URL",
    default="",
    description="SMTP server for outgoing mail, such as smtp://user:pass@host:587 "
    "(STARTTLS) or smtps://user:pass@host:465 (TLS). Leave empty to send no "
    "email; self-service password reset is then off.",
    secret=True,
)
EMAIL_RESET_ENABLED = bool(EMAIL_URL)
MAILERS = mailers_from_url(EMAIL_URL)

DEFAULT_FROM_EMAIL = env.get_str(
    "DEFAULT_FROM_EMAIL",
    default="webmaster@localhost",
    description="Sender address on outgoing email. Only used when EMAIL_URL is set.",
)


# Logging
# https://docs.djangoproject.com/en/6.1/topics/logging/

LOG_LEVEL = parse_log_level(
    env.get_str(
        "LOG_LEVEL",
        default="INFO",
        description="Minimum level written to the console log: DEBUG, INFO, "
        "WARNING, ERROR or CRITICAL.",
    )
)

# Empty means the profile's default: plain text here, JSON in prod. The raw value
# is kept so the prod settings can apply their own default to it.
LOG_FORMAT_OVERRIDE = env.get_str(
    "LOG_FORMAT",
    default="",
    description="Console log format: text or json (one JSON object per line). "
    "Leave empty for the profile default: text in development and tests, "
    "json in production.",
)
LOG_FORMAT = parse_log_format(LOG_FORMAT_OVERRIDE, default="text")

LOG_LEVEL_OVERRIDES = parse_logger_levels(
    env.get_str(
        "LOG_LEVELS",
        default="",
        description="Per-logger levels applied on top of LOG_LEVEL, as a comma "
        "list such as stats.sync=DEBUG,django.db.backends=WARNING. Empty "
        "changes nothing.",
    )
)

LOG_SQL_REQUESTED = env.get_bool(
    "LOG_SQL",
    default=False,
    description="Log every SQL query at DEBUG through django.db.backends. Only "
    "the development settings honour it; elsewhere it is ignored with a warning.",
)
# What is actually on: the dev settings turn this on when it was requested.
LOG_SQL = False

DEBUG_TOOLBAR_REQUESTED = env.get_bool(
    "DEBUG_TOOLBAR",
    default=True,
    description="Show django-debug-toolbar on pages. Only the development "
    "settings honour it; elsewhere the toolbar is never installed.",
)

SLOW_REQUEST_SECONDS = env.get_int(
    "SLOW_REQUEST_SECONDS",
    default=2,
    description="Log one line for any request that takes at least this many "
    "seconds, and for every 5xx response. 0 logs every request.",
)

GUNICORN_ACCESS_LOG = env.get_bool(
    "GUNICORN_ACCESS_LOG",
    default=False,
    description="Log one line per request from Gunicorn (the web role), without "
    "health probes and with invite and setup links masked. Off by default.",
)

# Logging is configured before the database is reachable, so only the
# environment sets the zone of log timestamps, not the value saved in the admin.
LOG_TIME_ZONE = str(env.override("SITE_TIME_ZONE") or DEFAULT_TIME_ZONE)

LOGGING = build_logging_config(
    level=LOG_LEVEL,
    json_output=LOG_FORMAT == "json",
    logger_levels=LOG_LEVEL_OVERRIDES,
    gunicorn_access=GUNICORN_ACCESS_LOG,
    time_zone=LOG_TIME_ZONE,
)

# Folder for per-run command log files. Only the dev settings set it.
COMMAND_LOG_DIR: Path | None = None


# Dev seed (E5-24); see docs/dev-seed.md. Only the dev and test settings seed.

DEV_SEED_RELEASE = env.get_str(
    "DEV_SEED_RELEASE",
    default="",
    description="GitHub release (owner/repo@tag) holding per-season CFBD "
    "snapshots named cfbd-<season>.tar.gz. When set, `seed_dev_data` with no "
    "source seeds from it, and falls back to the committed sample if it cannot "
    "be fetched. Development only.",
)
DEV_SEED_TOKEN = env.get_str(
    "DEV_SEED_TOKEN",
    default="",
    description="GitHub token that can read the DEV_SEED_RELEASE repository "
    "(fine-grained, Contents read-only). Development only.",
    secret=True,
)

# Error reporting
# Off unless SENTRY_DSN is set; reports are scrubbed (docs/error-reporting.md).

SENTRY_DSN = env.get_str(
    "SENTRY_DSN",
    default="",
    description="Sentry DSN. Setting it turns on error reporting with personal "
    "data and secrets scrubbed; nothing is sent while it is empty.",
    secret=True,
)
