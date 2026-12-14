"""Admin for Ballot."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import Ballot


@admin.register(Ballot)
class BallotAdmin(ReadOnlyModelAdmin[Ballot]):
    """Browse Ballot rows in the admin."""

    list_display = ("id", "voter", "season", "created_at", "updated_at")
    list_select_related = ("voter", "season")
    raw_id_fields = ("voter", "season", "ranking")
