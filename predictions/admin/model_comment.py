"""Admin for model comments, so staff can moderate from the admin too."""

from django.contrib import admin

from predictions.models import ModelComment


@admin.register(ModelComment)
class ModelCommentAdmin(admin.ModelAdmin[ModelComment]):
    """List comments with their model and whether they are hidden."""

    list_display = ("id", "model", "author", "created_at", "hidden_at")
    list_filter = ("hidden_at",)
    list_select_related = ("model", "author")
    search_fields = ("body",)
