"""The Group Poll page: the weekly poll built from members' ballots."""

import logging
from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from core.services.tables import Column, build_table
from rankings.services.group_poll_page import build_page, find_release

logger = logging.getLogger(__name__)

TITLE = "Group Poll"


class GroupPollView(LoginRequiredMixin, TemplateView):
    """Show a stored Group Poll; ``?season=`` and ``?week=`` choose it.

    Without parameters the newest poll is shown. Signed-in members only, as for
    rankings; the poll is built by the sweep, never by a page request.
    """

    template_name = "rankings/group_poll.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the poll table, the also-receiving-votes list and the voters."""
        context = super().get_context_data(**kwargs)
        release = find_release(
            self.request.GET.get("season", ""), self.request.GET.get("week", "")
        )
        context.update(page=None, table=None, title=TITLE)
        if release is None:
            return context
        page = build_page(release)
        table = build_table(
            caption=f"{TITLE}, {page.season} {page.label}",
            columns=[
                Column(label="Rank", numeric=True, frozen=True),
                Column(label="Team", frozen=True),
                Column(label="Points", numeric=True),
                Column(label="Move", numeric=True),
                Column(label="First-place votes", numeric=True, secondary=True),
                Column(label="Ballots listing", numeric=True, secondary=True),
                Column(label="High-low", numeric=True, secondary=True),
            ],
            rows=[
                (
                    r.rank,
                    r.team,
                    r.points,
                    r.movement,
                    r.first_place_votes,
                    r.voters,
                    r.spread,
                )
                for r in page.poll
            ],
            empty_title="No votes",
            empty_message="No ballot ranked a team this week.",
            table_id="group-poll",
        )
        context.update(page=page, table=table, week_key=page.key)
        return context
