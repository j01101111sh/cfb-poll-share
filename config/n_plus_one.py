"""Where django-zeal's middleware goes, for the settings that install it."""

SESSIONS = "django.contrib.sessions.middleware.SessionMiddleware"
ZEAL = "zeal.middleware.zeal_middleware"


def with_zeal_middleware(middleware: list[str]) -> list[str]:
    """Return ``middleware`` with zeal's just before the sessions one.

    Session and user loads then count as part of the request, while the health
    probes, which answer earlier, are left alone.
    """
    position = middleware.index(SESSIONS)
    return [*middleware[:position], ZEAL, *middleware[position:]]
