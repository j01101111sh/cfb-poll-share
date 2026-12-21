"""Admin for Thread."""

from django.contrib import admin

from core.admin.writable import LimitedEditModelAdmin
from forum.models import Thread


@admin.register(Thread)
class ThreadAdmin(LimitedEditModelAdmin[Thread]):
    """Browse threads; staff may only lock or hide one."""

    writable_reason = "Moderation: locking or hiding a thread."
    editable_fields = ("is_locked", "is_hidden")
    list_display = (
        "id",
        "category",
        "author",
        "title",
        "slug",
        "created_at",
        "last_post_at",
    )
    list_filter = ("is_locked", "is_hidden")
    search_fields = ("title",)
    list_select_related = ("category", "author")
    raw_id_fields = ("category", "author", "ranking", "team", "game")
