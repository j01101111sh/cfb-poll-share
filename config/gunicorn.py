"""Gunicorn settings for the web role.

The Docker image starts Gunicorn with ``--config python:config.gunicorn``.
Gunicorn reads the module-level names below as its settings. Values that
operators can change come from the Django settings, so they are read and
validated through the typed ``env`` helper like every other variable.
"""

from django.conf import settings

# Listen on every interface inside the container; Compose publishes the port.
bind = "0.0.0.0:8000"  # nosec B104  # inside the container; Compose decides what is published

workers = int(settings.WEB_CONCURRENCY)

# Gunicorn's own error log (worker boot, timeouts, killed workers) goes through
# the same console handler, filters and formatter as everything else, so in prod
# it is JSON and passes the redaction filter.
logconfig_dict = settings.LOGGING

# Access logging is off unless GUNICORN_ACCESS_LOG is set, so health probes
# every 30 seconds do not flood the log. Django still logs 4xx and 5xx responses.
# The switch lives in the gunicorn.access logger's level (see config/log_config.py),
# not in ``accesslog``, which would add Gunicorn's own plain-text handler.
accesslog = None
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'  # one compact line

# On SIGTERM (docker stop), Gunicorn stops accepting connections and gives
# in-flight requests this many seconds to finish before killing its workers.
# The container's stop timeout (Compose stop_grace_period) must be longer.
graceful_timeout = 30

# Worker heartbeat files go to memory, not the container's overlay filesystem,
# where a slow disk can make Gunicorn kill healthy workers.
worker_tmp_dir = "/dev/shm"  # nosec B108  # tmpfs inside the container, not a shared /tmp

# Gunicorn 27's control socket defaults to a file under $HOME, which is the
# read-only /app in the image. Nothing uses the socket, so it stays off.
control_socket_disable = True
