# Local type stubs

`django-types` (ADR 0002) does not yet cover `django.tasks`, which is new in
Django 6.0. The stubs in `django-stubs/tasks/` fill that gap for `ty`, which
finds them through `extra-paths` in `pyproject.toml` and merges them with the
installed `django-stubs` package.

They describe Django 6.1's public tasks API only. Delete them once
`django-types` ships its own `django.tasks` stubs.
