"""A nightly, consistent copy of the database for the host's backup to pick up.

Backing up is the host's job (docs/backup.md): it copies the whole data volume. A file
copy of the live database can catch it mid-write, so nestlog writes a snapshot with
SQLite's own backup every night and keeps the last few.
"""

import datetime as dt
import shutil
import sqlite3
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

KEEP = 14
JOB = "snapshot_database"


def folder() -> Path:
    return Path(settings.DATA_DIR) / "backups"


def snapshot_database(today: dt.date) -> Path:
    target = folder() / f"db-{today:%Y-%m-%d}.sqlite3"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".tmp")
    partial.unlink(missing_ok=True)
    if connection.in_atomic_block:  # the backup would wait forever for its own transaction
        raise RuntimeError("Take the database snapshot outside a transaction.")
    connection.ensure_connection()
    with sqlite3.connect(partial) as copy:
        connection.connection.backup(copy)
    copy.close()
    partial.replace(target)
    for old in snapshots()[:-KEEP]:
        old.unlink()
    return target


def snapshots() -> list[Path]:
    """Oldest first."""
    return sorted(folder().glob("db-*.sqlite3"))


def storage() -> dict:
    """Free space on the disk holding the data volume, and what nestlog's files take."""
    data = Path(settings.DATA_DIR)
    disk = shutil.disk_usage(data)
    used = sum(f.stat().st_size for f in data.rglob("*") if f.is_file())
    return {
        "free": disk.free,
        "total": disk.total,
        "used": used,
        # Little left: under a tenth of the disk, or under 2 GB however big the disk.
        "low": disk.free < disk.total / 10 or disk.free < 2 * 1024**3,
    }


def status() -> dict:
    """The last snapshot, how many are kept, and whether last night's is missing."""
    from nestlog.core.models import JobRun

    last = JobRun.objects.filter(name=JOB).values_list("last_success", flat=True).first()
    return {
        "last": last,
        "kept": len(snapshots()),
        "late": not last or timezone.now() - last > dt.timedelta(days=2),
    }
