import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from nestlog.core.scheduler import Job, run_due_jobs
from tests.test_check_listings import watched_house
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")


def at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=VIENNA)


@pytest.fixture
def daily():
    """A job due at 06:00 that records the days it ran for."""
    runs = []
    return runs, [Job("daily", dt.time(6, 0), runs.append)]


def test_a_job_that_never_ran_runs_at_once(daily):
    runs, jobs = daily

    run_due_jobs(at(6, 3), jobs)

    assert runs == [dt.date(2026, 12, 6)]


def test_a_job_runs_once_a_day_from_its_time(daily):
    runs, jobs = daily
    run_due_jobs(at(6, 6, 5), jobs)

    for now in [at(6, 14), at(6, 23, 59), at(7, 5, 59)]:
        run_due_jobs(now, jobs)
    assert runs == [dt.date(2026, 12, 6)]

    run_due_jobs(at(7, 6, 0), jobs)
    assert runs == [dt.date(2026, 12, 6), dt.date(2026, 12, 7)]


def test_missed_days_are_caught_up_once(daily):
    runs, jobs = daily
    run_due_jobs(at(6, 6), jobs)

    run_due_jobs(at(9, 11), jobs)
    run_due_jobs(at(9, 12), jobs)

    assert runs == [dt.date(2026, 12, 6), dt.date(2026, 12, 9)]


def test_a_failed_run_does_not_count_and_does_not_stop_other_jobs():
    attempts, ran = [], []

    def flaky(today):
        attempts.append(today)
        if len(attempts) == 1:
            raise RuntimeError("boom")

    jobs = [Job("flaky", dt.time(6, 0), flaky), Job("other", dt.time(6, 0), ran.append)]

    run_due_jobs(at(6, 7), jobs)
    run_due_jobs(at(6, 8), jobs)
    run_due_jobs(at(6, 9), jobs)

    assert len(attempts) == 2
    assert ran == [dt.date(2026, 12, 6)]


def test_the_daily_check_uses_the_date_in_vienna(alex, willhaben):
    willhaben[URL] = (200, listing_page(photos=[]).encode())
    house = watched_house(alex)
    just_after_midnight = dt.datetime(2026, 12, 6, 23, 30, tzinfo=dt.UTC)  # 00:30 in Vienna

    run_due_jobs(just_after_midnight)

    assert "checked 07.12.2026" in alex.get(house).text
