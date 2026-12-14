# CFB Poll Share documentation

[![CI](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml)
[![CodeQL](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml)
[![Publish image](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml)
[![Docs site](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/docs-pages.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/docs-pages.yml)
[![License: MIT](https://img.shields.io/github/license/j01101111sh/cfb-poll-share)](https://github.com/j01101111sh/cfb-poll-share/blob/main/LICENSE)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue)](https://github.com/j01101111sh/cfb-poll-share/blob/main/pyproject.toml)
[![Container image](https://img.shields.io/badge/ghcr.io-container%20image-2496ed?logo=docker&logoColor=white)](https://github.com/j01101111sh/cfb-poll-share/pkgs/container/cfb-poll-share)

A self-hosted Django app for college football stats: leaderboards, custom weighted rankings, and predictive models that lock before kickoff and are graded against Vegas and the polls. Pick the section that fits what you are doing.

| I want to... | Go to |
| --- | --- |
| Use the site: build rankings, read leaderboards | [Using the app](sections/using-the-app.md) |
| Follow or make predictive models and their grades | [Predictive models](sections/predictive-models.md) |
| Install, configure and maintain my own site | [Running your own site](sections/running-your-own.md) |
| Understand how CFBD data is synced and stored | [Data and syncing](sections/data-and-syncing.md) |
| Change the code | [Contributing](sections/contributing.md) |
| See why things are built the way they are | [Architecture decisions](sections/decisions.md) |

New to the project? Read the [user guide](user-guide.md) to use it, or the [self-hosting guide](self-hosting.md) to run it.

```{toctree}
:hidden:
:maxdepth: 2

sections/using-the-app
sections/predictive-models
sections/running-your-own
sections/data-and-syncing
sections/contributing
sections/decisions
```
