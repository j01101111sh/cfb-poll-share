"""Admin registrations for the forum app, one module per model."""

from forum.admin.category import CategoryAdmin
from forum.admin.post import PostAdmin
from forum.admin.post_report import PostReportAdmin
from forum.admin.post_revision import PostRevisionAdmin
from forum.admin.thread import ThreadAdmin

__all__ = [
    "CategoryAdmin",
    "PostAdmin",
    "PostReportAdmin",
    "PostRevisionAdmin",
    "ThreadAdmin",
]
