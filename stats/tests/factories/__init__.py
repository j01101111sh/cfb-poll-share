"""factory_boy factories for the stats app, one module per model."""

from stats.tests.factories.api_call_log import ApiCallLogFactory
from stats.tests.factories.cfbd_quota_state import CfbdQuotaStateFactory

__all__ = ["ApiCallLogFactory", "CfbdQuotaStateFactory"]
