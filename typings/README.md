# Local type stubs

`django-types` (ADR 0002) does not yet cover two modules new in Django 6.0:
`django.tasks` and `django.utils.csp`. The stubs in `django-stubs/tasks/` and
`django-stubs/utils/csp.pyi` fill that gap for `ty`, which finds them through
`extra-paths` in `pyproject.toml` and merges them with the installed
`django-stubs` package.

They describe Django 6.1's public API for those modules only. Delete each once
`django-types` ships its own stubs for it.
