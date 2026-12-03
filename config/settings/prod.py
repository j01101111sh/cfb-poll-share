"""Settings for production (the WSGI and ASGI entry points use these)."""

from config.env import env
from config.settings.base import *  # noqa: F403  # settings modules extend base

DEBUG = False

# Fail at startup, naming every missing variable, rather than run on dev defaults.
env.check_required()
