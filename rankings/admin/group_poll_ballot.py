"""Admin for GroupPollBallot."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import GroupPollBallot


@admin.register(GroupPollBallot)
class GroupPollBallotAdmin(ReadOnlyModelAdmin[GroupPollBallot]):
    """Browse GroupPollBallot rows in the admin."""

    list_display = ("id", "release", "voter", "voter_name", "ranking_title")
    search_fields = ("voter_name", "ranking_title")
    list_select_related = ("release", "voter")
    raw_id_fields = ("release", "voter")
