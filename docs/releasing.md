# Releasing

How a release goes from `main` to a published image. Versions follow
[SemVer](https://semver.org/). Tags are `vMAJOR.MINOR.PATCH`, and
pre-releases such as `v0.2.0-rc.1` are allowed.
While the major version is 0 (the current line, starting at `v0.1.0`), minor
releases may change behaviour and a bare `X` image tag is not published. Move to
1.0.0 once the manual test run and the real-device accessibility checks are done.

- **Patch** (1.0.1): fixes only, no new settings, safe to upgrade straight to.
- **Minor** (1.1.0): new features and settings with defaults, migrations that
  only add.
- **Major** (2.0.0): anything that needs action from the host, such as a
  removed setting or a data change that needs a manual step.

## What a tag does

Pushing a `v*.*.*` tag runs `.github/workflows/publish.yml`. It builds the
image natively on amd64 and arm64, smoke-tests each with the Compose stack,
and only then joins them into one manifest list on GHCR tagged `X.Y.Z`,
`X.Y`, `X` (not for 0.x), `latest` (not for pre-releases) and `sha-<commit>`.
A pre-release such as `v1.1.0-rc.1` gets only `1.1.0-rc.1` and `sha-<commit>`.
The version is baked in as `APP_VERSION` and shown in the footer. See
[docker.md](docker.md). The tag does not create a GitHub release; that is
done by hand in step 7.

## Checklist

1. **Every P0 issue is closed** and the milestone has nothing open that
   blocks the release.
2. **CI is green on `main`**: ruff, ty, pytest, frontend, pre-commit,
   CodeQL, and the end-to-end suite on both desktop and phone widths.
3. **The image build passes on both architectures** (the `publish` run for the
   latest `main` commit shows amd64 and arm64 smoke tests green). The
   Playwright end-to-end suite runs on amd64 only. The arm64 bar is the native
   smoke test, which boots the full Compose stack from the published image and
   checks it end to end through the health endpoints.
4. **Definition of Done met** ([definition-of-done.md](definition-of-done.md))
   and the docs are current (README, `docs/configuration.md`, UPGRADING.md).
5. **Release PR**, titled `Release vX.Y.Z` (prefix the issue id when one tracks it):
   - move `[Unreleased]` entries in `CHANGELOG.md` under the new version and
     date, and update the compare links at the bottom;
   - set `version` in `pyproject.toml`, run `uv lock` so `uv.lock` agrees, and
     set the default `IMAGE_TAG` in `compose.yaml` and the table in
     `docs/compose.md` to the same version (`config/tests/test_compose.py`
     fails when they differ);
   - write upgrade notes (new settings, slow or irreversible migrations,
     CFBD calls per month).
6. **Merge, then tag the merge commit**:

   ```sh
   git switch main && git pull
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

   Wait for the `publish` run on the tag to go green.
7. **Create the GitHub release** from the tag using
   [`.github/release-notes-template.md`](../.github/release-notes-template.md).
   Mark pre-releases as such.
8. **Check the result**:
   `docker buildx imagetools inspect ghcr.io/j01101111sh/cfb-poll-share:X.Y.Z`
   lists both `linux/amd64` and `linux/arm64`, the package is public, and a
   fresh `docker compose up -d` shows the new version in the footer.

A bad release is never deleted or retagged. Fix forward with a patch release.
