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
