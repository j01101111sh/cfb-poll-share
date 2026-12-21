"""Admin registrations for the core app, one module per model."""

from core.admin.branding import apply_branding
from core.admin.favorite import FavoriteAdmin
from core.admin.read_only import ReadOnlyModelAdmin
from core.admin.schedule_state import ScheduleStateAdmin
from core.admin.site_setting import SiteSettingAdmin
from core.admin.worker_heartbeat import WorkerHeartbeatAdmin

apply_branding()

__all__ = [
    "FavoriteAdmin",
    "ReadOnlyModelAdmin",
    "ScheduleStateAdmin",
    "SiteSettingAdmin",
    "WorkerHeartbeatAdmin",
    "apply_branding",
]
