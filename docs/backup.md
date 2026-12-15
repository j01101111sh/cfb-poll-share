# Backup and restore

Self-hosting means you own recovery. The optional `backup` profile of
`compose.yaml` saves two things on a schedule:

- the PostgreSQL database (`pg_dump`, custom format), which holds every synced
  season, user, ranking and prediction;
- the `app-data` volume, mounted at `/data`. It holds the generated
  `secret_key` and `field_encryption_key` files and anything else the app
  writes there, such as cached team logos.

Without `field_encryption_key` the encrypted settings in a restored database
cannot be read, and without `secret_key` everyone is logged out. A backup
therefore always takes both together.

Needs Docker Compose 2.23.1 or newer (the script is inline in `compose.yaml`,
so that file is all you have to copy).

## Turn it on

```sh
docker compose --profile backup up -d
```

The `backup` service takes a backup at once, then one every
`BACKUP_INTERVAL` seconds (a day by default). Settings go in `.env`; they are
read by Compose, so `.env.example` lists them commented out:

| Variable          | Default   | Meaning                                                                                              |
| ----------------- | --------- | ---------------------------------------------------------------------------------------------------- |
| `BACKUP_KEEP`     | `7`       | How many of the newest backups to keep. Older ones are deleted after each successful backup.         |
| `BACKUP_INTERVAL` | `86400`   | Seconds between backups.                                                                             |
| `BACKUP_PATH`     | `backups` | Where backups go. A bare name is a Docker volume; an absolute path such as `/srv/cfb-backups` is a host directory. |

Each backup is a directory named by its UTC time, for example
`20261204T031500Z/`, holding `database.dump` and `data.tar.gz`. It only
appears once both files are complete, and the files are readable by their
owner alone because the archive contains the secret keys.

```sh
docker compose --profile backup run --rm backup list    # names, oldest first
docker compose --profile backup run --rm backup once    # take one now
```

Cost: the profile adds one small container and runs no calls to CFBD, so it
does not use any of the monthly API quota.

### Keep a copy off this machine

Backups on the same disk do not survive losing the disk. Set `BACKUP_PATH` to
a host directory on another disk or a mounted network share, or copy that
directory elsewhere (`rsync`, `rclone`, a NAS snapshot). With a Docker volume,
copy files out with:

```sh
docker run --rm -v cfb_backups:/backups -v "$PWD":/out alpine cp -a /backups/. /out/
```

## Restore

The restore replaces the whole database and everything in `/data` with the
chosen backup. It works the same on the machine that took the backup and on a
fresh one.

1. **On a new machine,** install Docker, put `compose.yaml` and your `.env` in
   a directory, and make the backups available: set `BACKUP_PATH` to the
   directory holding the backup folders. Use the same `POSTGRES_USER`,
   `POSTGRES_DB` and `POSTGRES_PASSWORD` as before, or any values you like:
   the restore does not depend on them.
2. **Stop the application and the backup loop** so nothing writes during the
   restore (skip on a machine that has never been started):

   ```sh
   docker compose --profile backup stop web worker scheduler backup
   ```

3. **Restore** the newest backup, or name one from `list`:

   ```sh
   docker compose --profile backup run --rm backup restore
   docker compose --profile backup run --rm backup restore 20261204T031500Z
   ```

   It checks that both files in the backup can be read before it deletes
   anything, then drops and recreates the database's `public` schema, loads
   the dump in a single transaction (a failure leaves the database empty rather
   than half-filled) and replaces `/data` with the archive, keeping each
   file's owner and permissions.
4. **Start everything:**

   ```sh
   docker compose --profile backup up -d
   ```

   The image's startup runs any migrations newer than the backup. Run the same
   release the backup was taken from; downgrades are unsupported (see
   [UPGRADING.md](../UPGRADING.md)).

Check `http://localhost:8000/readyz`, then sign in with an account that
existed at the time of the backup.

## Verifying it works

`.github/scripts/backup-restore-check.sh` proves the procedure above. It fills
a throwaway stack with known rows and files, takes backups (checking the
retention), deletes every volume, restores onto a fresh stack and compares the
result, including the secret key's contents, owner and mode. It needs only
Docker and runs in CI as the `backup` job; run it yourself from the repository
root:

```sh
.github/scripts/backup-restore-check.sh
```

The pytest suite (`config/tests/test_backup.py`) covers the script's logic
without Docker, using stand-ins for the PostgreSQL tools.

## Notes

- Cached team logos (E5-04) must be stored under `DATA_DIR` so they are
  covered; E5-04 should keep them in a subdirectory of it.
- The Redis volume is a cache and is not backed up.
- A restore needs the `postgres` service; `run` starts it for you.
