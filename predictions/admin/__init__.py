"""Admin registrations for the predictions app, one module per model."""

from predictions.admin.grade_result import GradeAuditEventAdmin, GradeResultAdmin
from predictions.admin.model_audit_event import ModelAuditEventAdmin
from predictions.admin.model_comment import ModelCommentAdmin
from predictions.admin.predictive_model import PredictiveModelAdmin

__all__ = [
    "GradeAuditEventAdmin",
    "GradeResultAdmin",
    "ModelAuditEventAdmin",
    "ModelCommentAdmin",
    "PredictiveModelAdmin",
]
