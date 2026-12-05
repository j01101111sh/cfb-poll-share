# 0002. Static checks with ruff, strict ty and django-types

- Status: Accepted
- Date: 2026-12-03
- Issue: #106 (E1-03)
- Deciders: `j01101111sh`

## Context

`CLAUDE.md` requires strict typing with zero `ty` errors, a docstring on every
function (tests included), and a named rule code plus a reason on every
suppression. ty does not load mypy plugins, so `django-stubs`, which relies on
its mypy plugin to type managers, querysets and model fields, does not give ty
useful types.

## Options considered

### django-stubs

The most complete Django stubs, maintained alongside mypy.

- Pro: widest API coverage.
- Con: much of its precision comes from the mypy plugin, which ty ignores.

### django-types

A fork of django-stubs that types Django without a plugin, built for pyright
and other plugin-less checkers.

- Pro: works with ty as is. A probe showed `User.objects.get(...).username` as
  `str` and `.filter(...).first()` as `User | None`.
- Con: fewer maintainers; some dynamic APIs need explicit annotations, such as an
  `objects: ClassVar[Manager[Self]]` line on custom models.

## Decision

Use ty with every rule set to `error` (`[tool.ty.rules] all = "error"`), fail
on warnings, and ignore bare `type: ignore` comments. Use django-types for
Django. Ruff enforces pydocstyle (Google convention), annotations and
suppression codes on every module, tests included.

## Consequences

- Every suppression has the form
  `# ty: ignore[rule-code]  # reason` (or `# noqa: CODE  # reason`). ty
  rejects blanket and unused ignores, ruff rejects blanket `noqa`, and the
  `suppression-reason` pre-commit hook rejects a suppression with no trailing
  reason.
- `import random` is banned by ruff (`TID251`); use `secrets`.
- New third-party packages without inline types need a stubs package in the
  dev group, or a justified suppression.
- If ty adds plugin support or django-types falls behind Django 6.x, revisit
  this ADR.

## Validation

`uv run ty check` passes on the scaffold with these settings, and
`core/tests/test_tooling_config.py` fails if the strict settings or the
pre-commit hooks are removed.
