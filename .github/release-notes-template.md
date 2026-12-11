<!--
Copy this into the GitHub release description and fill it in. Delete the
comments and any empty section. Keep it in step with CHANGELOG.md.
-->

## Highlights

<!-- Two to five bullets a member of an instance would care about. -->

-

## Upgrade notes

<!-- Always present. Say "None" if there is nothing to do. Cover: new or
changed settings (also in docs/configuration.md), migrations that take long or
cannot be reversed, changes in CFBD API calls per month, removed features. -->

- Set `IMAGE_TAG=X.Y.Z` in `.env` unless you run `latest`.
- Back up first, then follow [UPGRADING.md](https://github.com/j01101111sh/cfb-poll-share/blob/main/UPGRADING.md).

## Changes

<!-- Added / Changed / Deprecated / Removed / Fixed / Security, as in the changelog. -->

## Image

```sh
docker pull ghcr.io/j01101111sh/cfb-poll-share:X.Y.Z
```

Published for `linux/amd64` and `linux/arm64`.

**Full changelog:** https://github.com/j01101111sh/cfb-poll-share/blob/main/CHANGELOG.md
