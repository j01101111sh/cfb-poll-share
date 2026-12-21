"""Admin for PostRevision."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from forum.models import PostRevision


@admin.register(PostRevision)
class PostRevisionAdmin(ReadOnlyModelAdmin[PostRevision]):
    """Browse PostRevision rows in the admin."""

    allow_delete = True

    list_display = ("id", "post", "saved_at")
    list_select_related = ("post",)
    raw_id_fields = ("post",)
