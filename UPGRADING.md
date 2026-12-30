# Upgrading

How to move a running install to a newer release.

## Check what you run

The footer of every page and the admin show the running version and commit,
for example `Version 1.2.3 (0ff8ff8)`. Release images show their version,
images from `main` show `edge`. From the command line:

```sh
docker compose exec web printenv APP_VERSION APP_COMMIT
```

Release notes and tags are on the
[releases page](https://github.com/j01101111sh/cfb-poll-share/releases).

## From 0.1.0

There is no upgrade path from 0.1.0: the migration history was rewritten. Reset
the database (`docker compose down -v`, which deletes all data) and start again.
See [docs/migrations.md](docs/migrations.md).

## Upgrade

The steps below apply to every other upgrade.

1. **Read the release notes** for every version between yours and the target.
2. **Back up first.** Migrations run on their own and cannot be undone
   (see below), so the backup is your only way back. With the optional
   `backup` profile (see [docs/backup.md](docs/backup.md)):

   ```sh
   docker compose --profile backup run --rm backup once
   ```

   It saves the database and `/data`, which holds the generated secret keys.
   Without the profile, do the same by hand:

   ```sh
   docker compose exec postgres pg_dump -U cfb -Fc cfb > cfb-backup.dump
   docker run --rm -v cfb_app-data:/data -v "$PWD":/backup alpine \
     tar czf /backup/cfb-app-data.tar.gz -C /data .
   ```

   Use your own `POSTGRES_USER` and `POSTGRES_DB` if you changed them.
3. **Set the new tag** in `.env`, for example `IMAGE_TAG=1.3.0`. Skip this if
   you run `IMAGE_TAG=latest`.
4. **Pull and restart:**

   ```sh
   docker compose pull
   docker compose up -d
   ```

5. **Check** the footer shows the new version and
   `docker compose ps` reports every service healthy.

Compose replaces the web, worker and scheduler containers. The worker gets
`WORKER_STOP_GRACE_PERIOD` (default 5 minutes) to finish its running task.

## Migrations run automatically

Each container waits for PostgreSQL, takes a database lock, runs
`migrate --noinput` and then starts. Containers that start together queue on
the lock, so a migration runs once. You never run `migrate` by hand. If a
migration fails, the container exits and logs the error; the failed migration
rolls back, and the site stays down until you fix it or restore your backup.
See [docs/docker.md](docs/docker.md).

## Downgrades are unsupported

Migrations only move forward. An older image started on a newer database may
fail or misread data. To go back, stop the stack, restore the database and
`/data` backups taken before the upgrade, set the older `IMAGE_TAG`, and start
again:

```sh
docker compose --profile backup stop web worker scheduler backup
docker compose --profile backup run --rm backup restore
docker compose --profile backup up -d
```

(`restore` takes the newest backup, or the name of one from `backup list`.
Restoring a manual `pg_dump` is `pg_restore --clean --if-exists` as before.)

If you did not take a backup, move forward to a fixed release instead.

## Tags

| Tag                | Moves when                          |
| ------------------ | ----------------------------------- |
| `1.2.3`            | never                               |
| `1.2`, `1`         | a patch or minor release ships      |
| `latest`           | any stable release ships            |
| `edge`             | `main` changes (unreleased, unsafe) |
| `sha-<commit>`     | never                               |

Pin a full version for production. See [docs/compose.md](docs/compose.md).
