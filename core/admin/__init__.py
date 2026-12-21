"""Admin registrations for the core app, one module per model."""

from core.admin.favorite import FavoriteAdmin
from core.admin.read_only import ReadOnlyModelAdmin
from core.admin.schedule_state import ScheduleStateAdmin
from core.admin.site_setting import SiteSettingAdmin
from core.admin.worker_heartbeat import WorkerHeartbeatAdmin
from core.admin.writable import LimitedEditModelAdmin, WritableModelAdmin

__all__ = [
    "FavoriteAdmin",
    "LimitedEditModelAdmin",
    "ReadOnlyModelAdmin",
    "ScheduleStateAdmin",
    "SiteSettingAdmin",
    "WorkerHeartbeatAdmin",
    "WritableModelAdmin",
]
