"""Optional features an admin can switch off (#585).

Each feature is a boolean runtime setting (``FEATURE_*``), so it resolves as
environment, then the admin, then the instance profile's default. A feature
that is off hides its pages and links, blocks its writes and stops its outbound
work; the data it already stored stays, so switching it back on restores it.

``FeatureGateMiddleware`` returns 404 for the URLs listed here, templates ask
with the ``{% feature %}`` tag, and services that act without a request call
:func:`is_enabled`.
"""

from dataclasses import dataclass

from core.services import runtime_settings


@dataclass(frozen=True, slots=True, kw_only=True)
class Feature:
    """One switchable feature: its setting and the URLs it owns."""

    name: str
    setting_key: str
    # URL names as ``namespace:name``; ``namespace:*`` covers a whole namespace.
    urls: frozenset[str]


FEATURES: tuple[Feature, ...] = (
    Feature(name="forum", setting_key="FEATURE_FORUM", urls=frozenset({"forum:*"})),
    Feature(
        name="model_comments",
        setting_key="FEATURE_MODEL_COMMENTS",
        urls=frozenset(
            {
                "predictions:comment-post",
                "predictions:comments-toggle",
                "predictions:comment-action",
            }
        ),
    ),
    Feature(
        name="webhooks",
        setting_key="FEATURE_WEBHOOKS",
        urls=frozenset(
            {
                "core:ops-webhooks",
                "core:ops-webhook-new",
                "core:ops-webhook-edit",
                "core:ops-webhook-delete",
                "core:ops-webhook-test",
            }
        ),
    ),
    Feature(
        name="share_images",
        setting_key="FEATURE_SHARE_IMAGES",
        urls=frozenset(
            {
                "rankings:image",
                "predictions:model-image",
                "predictions:bracket-image",
            }
        ),
    ),
    Feature(
        name="notifications",
        setting_key="FEATURE_NOTIFICATIONS",
        urls=frozenset(
            {
                "accounts:notifications",
                "accounts:notification-settings",
                "accounts:notifications-read-all",
                "accounts:notification-open",
                "accounts:notification-delete",
            }
        ),
    ),
    Feature(
        name="exports",
        setting_key="FEATURE_EXPORTS",
        urls=frozenset(
            {
                "rankings:export",
                "rankings:reddit",
                "predictions:game-log-export",
                "stats:leaderboard-export",
                "stats:player-leaderboard-export",
                "stats:team-game-log-export",
                "stats:team-game-log-export-code",
            }
        ),
    ),
    Feature(
        name="backtest",
        setting_key="FEATURE_BACKTEST",
        urls=frozenset(
            {
                "predictions:backtest-start",
                "predictions:backtest",
                "predictions:draft-backtest-start",
                "predictions:draft-backtest",
            }
        ),
    ),
    Feature(
        name="simulation",
        setting_key="FEATURE_SIMULATION",
        urls=frozenset(
            {
                "predictions:simulate",
                "predictions:simulation",
            }
        ),
    ),
    Feature(
        name="group_poll",
        setting_key="FEATURE_GROUP_POLL",
        urls=frozenset(
            {
                "rankings:group_poll",
                "rankings:group_poll_ballot",
                "rankings:group_poll_post",
            }
        ),
    ),
    Feature(
        name="brackets",
        setting_key="FEATURE_BRACKETS",
        urls=frozenset(
            {
                "predictions:brackets",
                "predictions:bracket-field-edit",
                "predictions:bracket-field",
                "predictions:bracket-new",
                "predictions:bracket-enter",
                "predictions:bracket-pool",
                "predictions:entry",
                "predictions:entry-settings",
                "predictions:bracket",
                "predictions:bracket-settings",
            }
        ),
    ),
    # Costs CFBD calls and has no pages of its own: the sync checks it.
    Feature(
        name="game_efficiency",
        setting_key="FEATURE_GAME_EFFICIENCY",
        urls=frozenset(),
    ),
    # Also stops the sync's player calls; the sync checks it (see sync_registry).
    Feature(
        name="player_stats",
        setting_key="FEATURE_PLAYER_STATS",
        urls=frozenset(
            {
                "stats:player-leaderboards",
                "stats:player-leaderboard-export",
                "stats:player-profile",
            }
        ),
    ),
    Feature(
        name="ranking_manual",
        setting_key="FEATURE_RANKING_MANUAL",
        urls=frozenset(
            {
                "rankings:new_manual",
            }
        ),
    ),
    Feature(
        name="ranking_points",
        setting_key="FEATURE_RANKING_POINTS",
        urls=frozenset(
            {
                "rankings:new_points",
                "rankings:preview_points",
            }
        ),
    ),
    Feature(
        name="ranking_formula",
        setting_key="FEATURE_RANKING_FORMULA",
        urls=frozenset(
            {
                "rankings:new_formula",
                "rankings:preview_formula",
            }
        ),
    ),
    Feature(
        name="ranking_stages",
        setting_key="FEATURE_RANKING_STAGES",
        urls=frozenset(
            {
                "rankings:new_stages",
                "rankings:preview_stages",
            }
        ),
    ),
    Feature(
        name="ranking_consensus",
        setting_key="FEATURE_RANKING_CONSENSUS",
        urls=frozenset(
            {
                "rankings:new_consensus",
            }
        ),
    ),
    Feature(
        name="ranking_adjusted",
        setting_key="FEATURE_RANKING_ADJUSTED",
        urls=frozenset(
            {
                "rankings:adjust_start",
                "rankings:adjust",
            }
        ),
    ),
)

FEATURES_BY_NAME: dict[str, Feature] = {f.name: f for f in FEATURES}

# Reverse lookup for the middleware: exact URL name, or namespace wildcard.
_BY_URL: dict[str, Feature] = {
    url: feature for feature in FEATURES for url in feature.urls
}


class UnknownFeatureError(KeyError):
    """Raised for a name that is not a switchable feature."""


def is_enabled(name: str) -> bool:
    """Return whether the feature called ``name`` is switched on.

    Raises:
        UnknownFeatureError: If ``name`` is not a feature.
    """
    try:
        feature = FEATURES_BY_NAME[name]
    except KeyError:
        raise UnknownFeatureError(name) from None
    return runtime_settings.get_bool(feature.setting_key)


def feature_for_url(namespace: str, url_name: str) -> Feature | None:
    """Return the feature that owns the URL, or ``None`` if it is always on."""
    return _BY_URL.get(f"{namespace}:{url_name}") or _BY_URL.get(f"{namespace}:*")
