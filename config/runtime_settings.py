"""Definitions of the settings that resolve at runtime (E3-05).

Most settings are read once at startup. The few listed here can change without
a restart, so each one resolves in this order: an environment variable, then the
``SiteSetting`` row an admin saved, then the default for the instance profile.
``core.services.runtime_settings`` does the resolving; this module only says
what the settings are, so it can run while Django settings load and so it never
imports a model.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config.env import Env, parse_bool, parse_int, parse_str

type SettingValue = str | int | bool
type SettingKind = Literal["str", "int", "bool", "choice", "timezone"]

PROFILE_KEY = "INSTANCE_PROFILE"
# Kickoff times in college football are usually quoted in Eastern time.
DEFAULT_TIME_ZONE = "America/New_York"
PROFILE_FRIENDS = "friends"
PROFILE_PUBLIC = "public"
INSTANCE_PROFILES: tuple[str, ...] = (PROFILE_FRIENDS, PROFILE_PUBLIC)
DEFAULT_PROFILE = PROFILE_FRIENDS


def parse_time_zone(raw: str) -> str:
    """Return ``raw`` if it names an IANA time zone such as ``America/Chicago``.

    Raises:
        ValueError: If the time zone database has no zone of that name.
    """
    name = parse_str(raw)
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError, OSError:
        raise ValueError(
            "expected an IANA time zone name such as America/Chicago"
        ) from None
    return name


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeSetting:
    """One runtime setting: its type, documentation and defaults."""

    key: str
    kind: SettingKind
    description: str
    default: SettingValue
    # Defaults that replace ``default`` for a given INSTANCE_PROFILE.
    profile_defaults: Mapping[str, SettingValue] = field(default_factory=dict)
    choices: tuple[str, ...] = ()
    # Secret values are masked in the admin and stored encrypted with
    # FIELD_ENCRYPTION_KEY (see core.services.secret_settings).
    secret: bool = False
    min_value: int | None = None
    max_value: int | None = None

    def parse(self, raw: str) -> SettingValue:
        """Parse ``raw`` (from the environment or the database) into this type.

        Raises:
            ValueError: If ``raw`` is not valid for this setting.
        """
        match self.kind:
            case "bool":
                return parse_bool(raw)
            case "int":
                number = parse_int(raw)
                if self.min_value is not None and number < self.min_value:
                    raise ValueError(
                        f"expected an integer of at least {self.min_value}"
                    )
                if self.max_value is not None and number > self.max_value:
                    raise ValueError(f"expected an integer of at most {self.max_value}")
                return number
            case "choice":
                value = parse_str(raw).lower()
                if value not in self.choices:
                    allowed = ", ".join(self.choices)
                    raise ValueError(f"expected one of {allowed}")
                return value
            case "str":
                return parse_str(raw)
            case "timezone":
                return parse_time_zone(raw)

    def default_for(self, profile: str) -> SettingValue:
        """Return the default when the instance runs with ``profile``."""
        return self.profile_defaults.get(profile, self.default)

    def serialize(self, value: SettingValue) -> str:
        """Return ``value`` as the text stored in the database."""
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    @property
    def type_name(self) -> str:
        """The type as the configuration reference names it."""
        return "str" if self.kind in ("choice", "timezone") else self.kind


RUNTIME_SETTINGS: tuple[RuntimeSetting, ...] = (
    RuntimeSetting(
        key=PROFILE_KEY,
        kind="choice",
        choices=INSTANCE_PROFILES,
        default=DEFAULT_PROFILE,
        description="Who the instance is for: friends (a small private group) or "
        "public (an open site). It sets the defaults of other runtime settings, "
        "such as a lower graded-game threshold for friends.",
    ),
    RuntimeSetting(
        key="SITE_TIME_ZONE",
        kind="timezone",
        default=DEFAULT_TIME_ZONE,
        description="The site's time zone, as an IANA name such as "
        "America/Chicago. Times are shown in it to visitors and to members who "
        "have not chosen their own zone. Log timestamps use it only when it is "
        "set in the environment, and pick up a change at the next restart. "
        "Stored data stays in UTC.",
    ),
    RuntimeSetting(
        key="REGISTRATION_MODE",
        kind="choice",
        choices=("invite_only", "open", "disabled"),
        default="invite_only",
        description="Who can sign up: invite_only (needs an invite), open "
        "(public signup page) or disabled (no signup, no invite redemption).",
    ),
    RuntimeSetting(
        key="SIGNUP_MAX_PER_IP",
        kind="int",
        min_value=1,
        default=5,
        description="Accounts one client IP address may create through the "
        "public signup page within the window. Only applies in open "
        "registration mode; invite redemption is not limited.",
    ),
    RuntimeSetting(
        key="SIGNUP_WINDOW_MINUTES",
        kind="int",
        min_value=1,
        default=60,
        description="Length in minutes of the public signup counting window. "
        "It starts at the first signup from an address.",
    ),
    RuntimeSetting(
        key="FORUM_MIN_ACCOUNT_AGE_MINUTES",
        kind="int",
        min_value=0,
        default=10,
        profile_defaults={"friends": 0},
        description="Minutes an account must exist before its owner can post "
        "in the forum. 0 turns the guard off. Staff are exempt.",
    ),
    RuntimeSetting(
        key="FORUM_MAX_POSTS_PER_HOUR",
        kind="int",
        min_value=1,
        default=10,
        description="Forum threads and replies one member may post per hour. "
        "Staff are exempt.",
    ),
    RuntimeSetting(
        key="FORUM_EDIT_WINDOW_MINUTES",
        kind="int",
        min_value=0,
        default=30,
        description="Minutes after posting that an author may edit their own "
        "forum post. 0 means no time limit. Staff see every earlier version.",
    ),
    RuntimeSetting(
        key="NOTIFICATION_RETENTION_DAYS",
        kind="int",
        min_value=1,
        default=90,
        description="Days to keep a notification after it has been read. "
        "Unread notifications are never deleted.",
    ),
    RuntimeSetting(
        key="NOTIFY_SYNC_SCHEDULED_COMPLETIONS",
        kind="bool",
        default=False,
        description="Whether staff are told when a scheduled weekly or game "
        "status sync finishes. Manual, backfill and re-derive runs always "
        "notify. Off by default because the status sync runs every few minutes "
        "in season.",
    ),
    RuntimeSetting(
        key="EXPORT_MAX_PER_USER",
        kind="int",
        min_value=1,
        default=20,
        description="CSV and JSON exports one member may start within the "
        "window. Every request counts, including one that is cut short.",
    ),
    RuntimeSetting(
        key="EXPORT_WINDOW_MINUTES",
        kind="int",
        min_value=1,
        default=10,
        description="Length in minutes of the export counting window. It "
        "starts at the member's first export.",
    ),
    RuntimeSetting(
        key="FEATURE_FORUM",
        kind="bool",
        default=True,
        description="Whether the forum is available. When off, its pages return "
        "404 and its links are hidden; existing posts are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_MODEL_COMMENTS",
        kind="bool",
        default=True,
        description="Whether members can comment on predictive models. When off, "
        "the comment section and its actions are hidden; existing comments are "
        "kept.",
    ),
    RuntimeSetting(
        key="FEATURE_WEBHOOKS",
        kind="bool",
        default=True,
        profile_defaults={PROFILE_PUBLIC: False},
        description="Whether outbound webhooks are available. When off, the "
        "webhook pages return 404 and nothing is sent; endpoints are kept. "
        "Defaults to off for the public profile, because a webhook makes the "
        "server send requests to a URL staff choose.",
    ),
    RuntimeSetting(
        key="FEATURE_SHARE_IMAGES",
        kind="bool",
        default=True,
        description="Whether share image cards are available. When off, the "
        "image endpoints return 404 and the share panels are hidden.",
    ),
    RuntimeSetting(
        key="FEATURE_NOTIFICATIONS",
        kind="bool",
        default=True,
        description="Whether in-app notifications are available. When off, the "
        "bell and inbox are hidden and no new notifications are stored; staff "
        "webhooks are not affected. Existing notifications are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_EXPORTS",
        kind="bool",
        default=True,
        description="Whether data exports (CSV, JSON, Excel, Reddit Markdown) "
        "are available. When off, the export endpoints return 404 and the "
        "download links are hidden.",
    ),
    RuntimeSetting(
        key="FEATURE_BACKTEST",
        kind="bool",
        default=True,
        profile_defaults={PROFILE_PUBLIC: False},
        description="Whether members can run web backtests of a ranking recipe on a past season. When off, the backtest form and pages are hidden and return 404. Defaults to off for the public profile, because a backtest is heavy work on request.",
    ),
    RuntimeSetting(
        key="FEATURE_SIMULATION",
        kind="bool",
        default=True,
        profile_defaults={PROFILE_PUBLIC: False},
        description="Whether members can simulate a model as of a past week. When off, the simulation form and pages are hidden and return 404. Defaults to off for the public profile, because a simulation is heavy work on request.",
    ),
    RuntimeSetting(
        key="FEATURE_GROUP_POLL",
        kind="bool",
        default=True,
        description="Whether the Group Poll is available. When off, its pages return 404 and its links are hidden; saved ballots are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_BRACKETS",
        kind="bool",
        default=True,
        description="Whether playoff brackets and the bracket pool are available. When off, their pages return 404 and their links are hidden; saved brackets and entries are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_MANUAL",
        kind="bool",
        default=True,
        description="Whether members can create new hand-ordered rankings. When off, the create page and its link are hidden; existing rankings of that type stay and can still be viewed and edited.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_POINTS",
        kind="bool",
        default=True,
        description="Whether members can create new game-points rankings. When off, the create and preview pages and the link are hidden; existing rankings of that type are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_FORMULA",
        kind="bool",
        default=True,
        description="Whether members can create new formula rankings. When off, the create and preview pages and the link are hidden; existing rankings of that type are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_STAGES",
        kind="bool",
        default=True,
        description="Whether members can create new multi-step rankings. When off, the create and preview pages and the link are hidden; existing rankings of that type are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_CONSENSUS",
        kind="bool",
        default=True,
        description="Whether members can create new consensus rankings. When off, the create page and its link are hidden; existing rankings of that type are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_RANKING_ADJUSTED",
        kind="bool",
        default=True,
        description="Whether members can start a hand adjustment of a ranking. When off, the Adjust by hand button and pages are hidden; existing adjusted rankings are kept.",
    ),
    RuntimeSetting(
        key="FEATURE_GAME_EFFICIENCY",
        kind="bool",
        default=False,
        description="Whether the sync loads per-game efficiency stats (PPA, "
        "success rate, explosiveness, havoc) from CFBD's advanced box score, one "
        "API call per FBS game. Off by default because it spends CFBD quota. "
        "When off, no calls are made; stored data is kept and keeps working.",
    ),
    RuntimeSetting(
        key="FEATURE_PLAYER_STATS",
        kind="bool",
        default=False,
        description="Whether the app ingests and shows player stats: rosters, "
        "player season and game stats, the player leaderboard, player profiles, "
        "player search results and roster links. Off by default. When off, the "
        "sync makes no player calls (about 18 fewer CFBD calls a season) and "
        "player pages return 404; player data already stored is kept.",
    ),
    RuntimeSetting(
        key="GAME_EFFICIENCY_MAX_CALLS_PER_RUN",
        kind="int",
        min_value=1,
        default=60,
        description="Most CFBD calls one sync run makes for per-game efficiency "
        "stats, oldest games first, so a backfill spreads over several runs. "
        "Only used while FEATURE_GAME_EFFICIENCY is on.",
    ),
    RuntimeSetting(
        key="GAME_EFFICIENCY_CONCURRENCY",
        kind="int",
        min_value=1,
        max_value=4,
        default=1,
        description="Worker threads the per-game efficiency sync uses to fetch "
        "box scores. Call starts stay about a second apart however many run, and "
        "a CFBD throttle pauses all of them, so this speeds a backfill up without "
        "changing the calls spent. 1 is serial. "
        "Only used while FEATURE_GAME_EFFICIENCY is on.",
    ),
    RuntimeSetting(
        key="CFBD_API_KEY",
        kind="str",
        default="",
        secret=True,
        description="CollegeFootballData API key used by background syncs. "
        "Page requests never call the API.",
    ),
    RuntimeSetting(
        key="PREDICTIVE_LEADERBOARD_MIN_GRADED",
        kind="int",
        min_value=1,
        default=25,
        profile_defaults={PROFILE_FRIENDS: 10, PROFILE_PUBLIC: 25},
        description="Graded games a model needs to rank on the predictive "
        "leaderboard; models below it are listed as provisional. Defaults to 10 "
        "for the friends profile and 25 for public.",
    ),
    RuntimeSetting(
        key="LOCK_LEAD_MINUTES",
        kind="int",
        min_value=1,
        max_value=1440,
        default=60,
        description="Minutes before kickoff that a model's pick for a game is "
        "made and locked. Picks use only data known at that moment, so a shorter "
        "lead uses fresher data but leaves less room if the worker is down.",
    ),
    RuntimeSetting(
        key="POSTPONEMENT_HOURS",
        kind="int",
        min_value=1,
        max_value=720,
        default=24,
        description="Hours a game's kickoff must move later, after a pick was "
        "locked, for the game to count as postponed. A postponed game's pick is "
        "voided and made again before the new kickoff; a smaller move keeps the "
        "pick.",
    ),
    RuntimeSetting(
        key="SYNC_ENABLED",
        kind="bool",
        default=True,
        description="Whether scheduled CFBD syncs run. Turn off to stop all "
        "scheduled API calls, for example when the monthly quota is spent.",
    ),
    RuntimeSetting(
        key="SYNC_STATUS_INTERVAL_MINUTES",
        kind="int",
        min_value=1,
        default=30,
        description="Minutes between game-day status syncs (scores and kickoff "
        "changes). Each sync is a billable CFBD call, so shorter intervals use "
        "more of the monthly quota.",
    ),
    RuntimeSetting(
        key="SYNC_WEEKLY_WEEKDAY",
        kind="int",
        min_value=0,
        max_value=6,
        default=2,
        description="Weekday of the weekly in-season sync, 0 for Monday to 6 for "
        "Sunday. The default, Wednesday, comes after the Tuesday CFP ranking "
        "and the Monday night games.",
    ),
    RuntimeSetting(
        key="SYNC_WEEKLY_HOUR_UTC",
        kind="int",
        min_value=0,
        max_value=23,
        default=9,
        description="Hour (UTC, 0 to 23) the weekly in-season sync starts. If "
        "the worker was down then, the sync runs when it is back.",
    ),
    RuntimeSetting(
        key="CFBD_BACKFILL_SEASONS",
        kind="int",
        min_value=1,
        default=1,
        description="Seasons the first sync loads, counting the current one: 1 "
        "syncs only the current season, 3 adds the two before it. Each season "
        "costs several CFBD calls from the monthly quota.",
    ),
    RuntimeSetting(
        key="CFBD_MONTHLY_LIMIT",
        kind="int",
        min_value=1,
        default=1000,
        description="Monthly CFBD call allowance used until a quota snapshot "
        "reports the real limit. The free tier is 1,000 calls.",
    ),
    RuntimeSetting(
        key="QUOTA_WARN_PERCENT",
        kind="int",
        min_value=1,
        default=80,
        description="Percent of the monthly CFBD quota used at which the budget "
        "guard starts logging warnings.",
    ),
    RuntimeSetting(
        key="QUOTA_PAUSE_PERCENT",
        kind="int",
        min_value=1,
        default=95,
        description="Percent of the monthly CFBD quota used at which the budget "
        "guard pauses every sync except the essential game-status syncs. The "
        "calls left above this percent are the reserve for those syncs.",
    ),
    RuntimeSetting(
        key="QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES",
        kind="int",
        min_value=1,
        default=360,
        description="Fewest minutes between quota snapshots taken after syncs. "
        "Each snapshot is a billable /info call, so a short interval spends "
        "quota on checking it.",
    ),
    RuntimeSetting(
        key="QUOTA_REFRESH_INTERVAL_DAYS",
        kind="int",
        min_value=1,
        default=7,
        description="Days between scheduled quota refreshes. The scheduled job "
        "takes an /info snapshot when the latest one is older than this and "
        "syncs are on. Each snapshot is a billable call.",
    ),
    RuntimeSetting(
        key="QUOTA_CHECK_ON_CREATE",
        kind="bool",
        default=False,
        description="Whether to check the CFBD quota once when a key is first "
        "set, even if syncs are off, so the real limit shows before any sync. "
        "Costs one call, once.",
    ),
    RuntimeSetting(
        key="RAW_ERROR_RETENTION_DAYS",
        kind="int",
        min_value=1,
        default=30,
        description="Days to keep the archived bodies of failed CFBD calls, which "
        "the API call inspector shows. At most the newest five per request are "
        "kept in any case.",
    ),
    RuntimeSetting(
        key="RAW_ERROR_ARCHIVE_MAX_MB",
        kind="int",
        min_value=1,
        default=25,
        description="Most megabytes of failed-call bodies (compressed) to keep. "
        "Over it, the oldest failures are deleted first.",
    ),
)

RUNTIME_SETTINGS_BY_KEY: Mapping[str, RuntimeSetting] = {
    setting.key: setting for setting in RUNTIME_SETTINGS
}


def register_runtime_settings(env: Env) -> None:
    """Register each setting's environment variable and check its current value.

    Registering puts the variables in the configuration reference and
    ``.env.example``, and an invalid value stops startup with a clear message.
    """
    for setting in RUNTIME_SETTINGS:
        env.get_override(
            setting.key,
            setting.parse,
            type_name=setting.type_name,
            description=f"{setting.description} Overrides the value set in the "
            "admin, which then becomes read-only there. Leave unset to manage "
            "it in the admin.",
            secret=setting.secret,
        )
