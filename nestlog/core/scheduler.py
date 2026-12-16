"""Daily background jobs, run by `manage.py scheduler` in its own container.

A job is due when its time of day (in TIME_ZONE) has passed since its last
successful run. After downtime, a job runs once, not once per missed day. A
failed run is not recorded, so the next tick retries it; jobs keep their own
per-item state (e.g. Listing.checked_on) so a retry does not repeat work.
"""

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass

from django.utils import timezone

from nestlog.core import backup
from nestlog.core.analysis import run_pending_analyses
from nestlog.core.auctions import check_auctions, fetch_watched_files, judge_auctions
from nestlog.core.land_prices import update_land_prices
from nestlog.core.listing_check import check_listings
from nestlog.core.mail import check_mail_if_due
from nestlog.core.models import JobRun

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    name: str
    at: dt.time
    run: Callable[[dt.date], object]


JOBS = [
    Job("check_listings", dt.time(6, 0), check_listings),
    Job("check_auctions", dt.time(6, 30), check_auctions),
    Job("update_land_prices", dt.time(5, 0), update_land_prices),
    Job(backup.JOB, dt.time(3, 0), backup.snapshot_database),
]


def run_due_jobs(now: dt.datetime, jobs: list[Job] = JOBS) -> None:
    local = timezone.localtime(now)
    for job in jobs:
        due = _last_due(local, job.at)
        last = JobRun.objects.filter(name=job.name).values_list("last_success", flat=True).first()
        if last and last >= due:
            continue
        log.info("Running %s", job.name)
        try:
            job.run(local.date())
        except Exception:
            log.exception("Job %s failed", job.name)
            continue
        JobRun.objects.update_or_create(name=job.name, defaults={"last_success": now})


def _last_due(local: dt.datetime, at: dt.time) -> dt.datetime:
    """The latest moment at or before `local` when the job's time of day was reached."""
    today = local.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    return today if today <= local else today - dt.timedelta(days=1)


def tick(now: dt.datetime) -> None:
    """One round of the scheduler: daily jobs, the mail check, waiting analyses and
    auction checks."""
    run_due_jobs(now)
    steps = [
        ("Mail check", lambda: check_mail_if_due(now)),
        ("Files of watched auctions", fetch_watched_files),
        ("Analyses", run_pending_analyses),
        ("Auction checks", judge_auctions),
    ]
    for name, step in steps:
        try:
            step()
        except Exception:
            log.exception("%s failed", name)
