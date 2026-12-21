"""Let staff manage forum categories."""

from django.contrib import admin

from core.admin.writable import WritableModelAdmin
from forum.models import Category


@admin.register(Category)
class CategoryAdmin(WritableModelAdmin[Category]):
    """Add, rename and reorder categories. Threads are moderated on the site."""

    writable_reason = "Staff add, rename and reorder forum categories."
    list_display = ("name", "slug", "access", "position")
    list_filter = ("access",)
    list_editable = ("position",)
    prepopulated_fields = {"slug": ("name",)}  # noqa: RUF012  # Django declares this as a plain dict
