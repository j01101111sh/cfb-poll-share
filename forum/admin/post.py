"""Admin for Post."""

from django.contrib import admin

from core.admin.writable import LimitedEditModelAdmin
from forum.models import Post


@admin.register(Post)
class PostAdmin(LimitedEditModelAdmin[Post]):
    """Browse posts; staff may only hide or unhide one."""

    writable_reason = "Moderation: hiding a post."
    editable_fields = ("is_hidden",)
    list_display = ("id", "thread", "author", "created_at", "is_hidden", "edited_at")
    list_filter = ("is_hidden",)
    list_select_related = ("thread", "author")
    raw_id_fields = ("thread", "author")
