# Backup and restore

Backing up is the host's job. nestlog keeps everything in **one data volume**
(`/data` in the containers, `data` in `compose.yaml`) and only makes sure that
volume always holds a consistent copy of the database.

## What is in the volume

| Path | What |
| --- | --- |
| `db.sqlite3` (+ `db.sqlite3-wal`, `db.sqlite3-shm`) | the live database: houses, prices, votes, analyses, mail metadata |
| `backups/db-YYYY-MM-DD.sqlite3` | nightly database snapshots, the last 14 |
| `photos/` | house photos you uploaded |
| `listing-photos/` | photos downloaded from willhaben listings |
| `mails/` | every mail as received (`.eml`) |
| `documents/` | attachments and uploaded documents |

Admin shows how much space is left on the disk that holds the volume and how
much nestlog uses ("Storage: …"); the line turns red below 10 % or 2 GB free.

The Proton Mail Bridge keeps its own volume (`nestlog_protonmail`). It holds
only the Bridge's login and cache; it can be set up again, so backing it up is
optional.

## The nightly snapshot

Copying `db.sqlite3` while nestlog runs can catch it in the middle of a write:
SQLite keeps recent changes in the `-wal` file, and a file copy may take one
without the other. So at **03:00** the scheduler writes a consistent copy with
SQLite's own backup to `backups/db-YYYY-MM-DD.sqlite3` and deletes all but the
newest 14. Admin shows the last one ("Database snapshot: …") and warns when it
is more than two days old.

## Backing up the volume

Back up the whole volume with your usual tool, at any time after 03:00. The
live database file in that copy may be inconsistent; the newest snapshot in
`backups/` is not, and that is the one to restore from. Files under `photos/`,
`listing-photos/`, `mails/` and `documents/` are written once and never
changed, so a live copy of them is fine.

Find where Docker keeps the volume:

```sh
docker volume inspect nestlog_data --format '{{ .Mountpoint }}'
```

(The name is `<stack>_data`; `docker volume ls` lists them.) Then point the
backup at that directory, for example with restic:

```sh
restic -r /mnt/backup/nestlog backup /var/lib/docker/volumes/nestlog_data/_data
```

Or back up the whole VM or host as you do for your other services.

## Restore

1. **Stop the stack** (in Dockge: *Stop*; or `docker compose down`). Both
   services must be stopped, or they keep writing.
2. **Put the files back** into the volume from your backup: `photos/`,
   `listing-photos/`, `mails/`, `documents/` and `backups/`.
3. **Put the database back from a snapshot**, not from the copied live file:

   ```sh
   cd /var/lib/docker/volumes/nestlog_data/_data
   rm -f db.sqlite3 db.sqlite3-wal db.sqlite3-shm
   cp backups/db-2026-12-09.sqlite3 db.sqlite3
   ```

4. **Start the stack.** The web service applies any newer database migrations
   on start, so a snapshot from an older version works with a newer image.

Changes since the snapshot are lost: anything entered after 03:00 that day.
Mails that arrived after the snapshot come back by themselves: the snapshot
remembers an older position in the IMAP folder, so the next mail check reads
them again (as long as they are still in the folder).
