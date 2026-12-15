"""Models for the forum app, one module per model."""

from forum.models.category import Category, CategoryAccess
from forum.models.post import MAX_BODY_LENGTH, Post
from forum.models.post_report import MAX_DETAILS_LENGTH, PostReport, ReportReason
from forum.models.post_revision import PostRevision
from forum.models.thread import MAX_TITLE_LENGTH, Thread

__all__ = [
    "MAX_BODY_LENGTH",
    "MAX_DETAILS_LENGTH",
    "MAX_TITLE_LENGTH",
    "Category",
    "CategoryAccess",
    "Post",
    "PostReport",
    "PostRevision",
    "ReportReason",
    "Thread",
]
