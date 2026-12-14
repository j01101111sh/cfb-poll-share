"""Admin for Thread."""

from django.contrib import admin

from forum.models import Thread


@admin.register(Thread)
class ThreadAdmin(admin.ModelAdmin[Thread]):
    """Browse Thread rows in the admin."""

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
