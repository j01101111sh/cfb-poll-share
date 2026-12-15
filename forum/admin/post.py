"""Admin for Post."""

from django.contrib import admin

from forum.models import Post


@admin.register(Post)
class PostAdmin(admin.ModelAdmin[Post]):
    """Browse Post rows in the admin."""

    list_display = ("id", "thread", "author", "created_at", "is_hidden", "edited_at")
    list_filter = ("is_hidden",)
    list_select_related = ("thread", "author")
    raw_id_fields = ("thread", "author")
