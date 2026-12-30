"""Squashed migration of the ``admin`` app."""

# The installed package's migrations that ``0001_initial`` here stands in for.
FOLDED: tuple[str, ...] = (
    "0001_initial",
    "0002_logentry_remove_auto_add",
    "0003_logentry_add_action_flag_choices",
)
