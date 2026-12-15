"""Let staff manage forum categories."""

from django.contrib import admin

from forum.models import Category


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin[Category]):
    """Add, rename and reorder categories. Threads are moderated on the site."""

    list_display = ("name", "slug", "access", "position")
    list_filter = ("access",)
    list_editable = ("position",)
    prepopulated_fields = {"slug": ("name",)}  # noqa: RUF012  # Django declares this as a plain dict
