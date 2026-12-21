"""Admin for model comments, so staff can moderate from the admin too."""

from django.contrib import admin

from core.admin.writable import LimitedEditModelAdmin
from predictions.models import ModelComment


@admin.register(ModelComment)
class ModelCommentAdmin(LimitedEditModelAdmin[ModelComment]):
    """List comments; staff may only hide or unhide one, not rewrite it."""

    writable_reason = (
        "Moderation: hiding a comment. Posting goes through the comment service."
    )
    editable_fields = ("hidden_at",)
    list_display = ("id", "model", "author", "created_at", "hidden_at")
    list_filter = ("hidden_at",)
    list_select_related = ("model", "author")
    search_fields = ("body",)
