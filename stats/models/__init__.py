"""Models for the stats app, one module per model."""

from stats.models.api_call_log import ApiCallLog
from stats.models.cfbd_quota_state import CfbdQuotaState

__all__ = ["ApiCallLog", "CfbdQuotaState"]
