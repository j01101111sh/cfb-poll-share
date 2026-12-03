"""URL paths of the health endpoints.

Kept free of Django imports, because the logging config reads them before the
app registry is ready.
"""

HEALTHZ_PATH = "/healthz"
READYZ_PATH = "/readyz"
HEALTH_CHECK_PATHS: frozenset[str] = frozenset({HEALTHZ_PATH, READYZ_PATH})
