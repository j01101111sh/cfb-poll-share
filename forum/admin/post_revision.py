"""Admin for PostRevision."""

from django.contrib import admin

from forum.models import PostRevision


@admin.register(PostRevision)
class PostRevisionAdmin(admin.ModelAdmin[PostRevision]):
    """Browse PostRevision rows in the admin."""

    list_display = ("id", "post", "saved_at")
    list_select_related = ("post",)
    raw_id_fields = ("post",)
