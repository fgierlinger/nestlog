"""A nightly, consistent copy of the database for the host's backup to pick up."""

import datetime as dt
import shutil
import sqlite3
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from nestlog.core import backup
from nestlog.core.models import House, JobRun
from nestlog.core.scheduler import JOBS, run_due_jobs

# The snapshot cannot run inside the transaction a normal test wraps itself in.
pytestmark = pytest.mark.django_db(transaction=True)

VIENNA = ZoneInfo("Europe/Vienna")


def snapshots(data_dir):
    return sorted(p.name for p in (data_dir / "backups").glob("db-*.sqlite3"))


# S1: a readable copy


def test_the_snapshot_is_a_readable_copy_of_the_database(data_dir):
    House.objects.create(title="Einfamilienhaus Leni")

    backup.snapshot_database(dt.date(2026, 12, 9))

    copy = data_dir / "backups" / "db-2026-12-09.sqlite3"
    with sqlite3.connect(copy) as db:
        assert db.execute("select title from core_house").fetchall() == [("Einfamilienhaus Leni",)]
    assert not list((data_dir / "backups").glob("*.tmp"))


# S2: the last 14 are kept


def test_only_the_14_newest_are_kept(data_dir):
    start = dt.date(2026, 12, 1)
    for day in range(16):
        backup.snapshot_database(start + dt.timedelta(days=day))

    kept = snapshots(data_dir)
    assert len(kept) == 14
    assert kept[0] == "db-2026-12-03.sqlite3" and kept[-1] == "db-2026-12-16.sqlite3"


def test_the_same_day_twice_replaces_its_snapshot(data_dir):
    backup.snapshot_database(dt.date(2026, 12, 9))
    House.objects.create(title="Neu")

    backup.snapshot_database(dt.date(2026, 12, 9))

    with sqlite3.connect(data_dir / "backups" / "db-2026-12-09.sqlite3") as db:
        assert db.execute("select count(*) from core_house").fetchone() == (1,)


# S3: the scheduler runs it nightly


def test_the_scheduler_takes_it_at_three(data_dir):
    jobs = [job for job in JOBS if job.name == "snapshot_database"]
    assert jobs[0].at == dt.time(3, 0)

    run_due_jobs(dt.datetime(2026, 12, 9, 3, 5, tzinfo=VIENNA), jobs)

    assert snapshots(data_dir) == ["db-2026-12-09.sqlite3"]


# S4: Admin


def test_admin_shows_the_last_snapshot(alex, data_dir):
    backup.snapshot_database(timezone.localdate())
    JobRun.objects.create(name="snapshot_database", last_success=timezone.now())

    page = alex.get("/manage/").text

    assert f"Database snapshot: {timezone.localtime():%d.%m.%Y}" in page
    assert "1 kept" in page
    assert "warn-text" not in page[page.index("Database snapshot") :][:300]


@pytest.mark.parametrize("days", [None, 3])
def test_admin_warns_when_missing_or_old(alex, data_dir, days):
    if days:
        JobRun.objects.create(
            name="snapshot_database", last_success=timezone.now() - dt.timedelta(days=days)
        )

    line = alex.get("/manage/").text
    line = line[line.index("Database snapshot") :][:400]

    assert "warn-text" in line
    assert "docs/backup.md" in line


# Free space for the data volume


def disk(monkeypatch, total_gb, free_gb):
    gb = 1024**3
    usage = shutil._ntuple_diskusage(total_gb * gb, (total_gb - free_gb) * gb, free_gb * gb)
    monkeypatch.setattr("nestlog.core.backup.shutil.disk_usage", lambda path: usage)


def storage_line(client):
    page = client.get("/manage/").text
    start = page.index("Storage:")
    return page[start : page.index("</p>", start)]


def test_admin_shows_free_space_and_what_nestlog_uses(alex, data_dir, monkeypatch):
    disk(monkeypatch, 50, 20)
    (data_dir / "mails").mkdir()
    (data_dir / "mails" / "a.eml").write_bytes(b"x" * 3 * 1024 * 1024)

    line = storage_line(alex)

    assert "20,0 GB free of 50,0 GB" in line
    assert "nestlog uses 3,0 MB" in line
    assert "bad-text" not in line


@pytest.mark.parametrize(("total", "free"), [(50, 4), (500, 1)])
def test_little_space_left_turns_red(alex, monkeypatch, total, free):
    disk(monkeypatch, total, free)

    assert "bad-text" in storage_line(alex)
