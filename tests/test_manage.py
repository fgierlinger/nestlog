import datetime as dt
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.utils import timezone

from nestlog.core.health import beat
from nestlog.core.models import Analysis, House

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")


def analysis(house, at, cost, state="done", model="claude-opus-5-5", trigger="auto", version=1):
    a = Analysis.objects.create(
        house=house,
        state=state,
        trigger=trigger,
        model=model if state == "done" else "",
        version=version if state == "done" else None,
        input_tokens=40000 if state == "done" else 0,
        output_tokens=3000 if state == "done" else 0,
        cost_usd=Decimal(cost) if state == "done" else None,
        error="" if state == "done" else "The API key was not accepted.",
    )
    Analysis.objects.filter(pk=a.pk).update(created_at=at)
    return a


@pytest.fixture
def houses():
    return House.objects.create(title="Haus Eins"), House.objects.create(title="Haus Zwei")


def text_between(page, start, end):
    """The visible text of the page between two markers, tags removed."""
    i = page.index(start)
    return " ".join(re.sub(r"<[^>]+>", " ", page[i : page.index(end, i)]).split())


def test_totals_for_this_month_and_overall(alex, houses):
    eins, zwei = houses
    now = timezone.now()
    analysis(eins, now, "0.22")
    analysis(zwei, now, "0.11", model="claude-sonnet-5-5")
    analysis(eins, now - dt.timedelta(days=62), "0.50")

    page = alex.get("/manage/").text

    assert "This month: $0,33 · 2 analyses" in page
    assert "Overall: $0,83 · 3 analyses" in page


def test_costs_per_month_follow_vienna_time(alex, houses):
    eins, _ = houses
    analysis(eins, dt.datetime(2026, 11, 30, 23, 30, tzinfo=dt.UTC), "0.20")  # 1 Dec in Vienna
    analysis(eins, dt.datetime(2026, 11, 15, 12, 0, tzinfo=VIENNA), "0.10")

    months = text_between(alex.get("/manage/").text, 'id="per-month"', "</table>")

    assert months.index("December 2026 1 $0,20") < months.index("November 2026 1 $0,10")


def test_most_expensive_houses_first(alex, houses):
    eins, zwei = houses
    now = timezone.now()
    analysis(eins, now, "0.10")
    analysis(zwei, now, "0.22")
    analysis(zwei, now, "0.22", version=2)

    table = text_between(alex.get("/manage/").text, 'id="per-house"', "</table>")

    assert table.index("Haus Zwei 2 $0,44") < table.index("Haus Eins 1 $0,10")
    assert f'href="/houses/{zwei.pk}/"' in alex.get("/manage/").text


def test_every_analysis_is_listed_newest_first(alex, houses):
    eins, zwei = houses
    now = timezone.now()
    analysis(eins, now - dt.timedelta(hours=2), "0.22", trigger="manual")
    analysis(zwei, now - dt.timedelta(hours=1), "0", state="failed")

    rows = text_between(alex.get("/manage/").text, 'id="analyses"', "</table>")

    assert rows.index("Haus Zwei") < rows.index("Haus Eins")
    assert "failed $0,00" in rows
    assert "v1 Opus 5.5 Requested 40.000 / 3.000 $0,22" in rows


def test_admin_is_linked_from_the_top_bar(alex):
    page = alex.get("/").text

    assert 'href="/manage/"' in page
    assert 'href="/admin/"' in alex.get("/manage/").text


def test_scheduler_status_is_shown(alex):
    beat("scheduler", version=settings.NESTLOG_VERSION)

    page = alex.get("/manage/").text

    assert "Scheduler: last seen" in page
    assert f"version {settings.NESTLOG_VERSION}" in page
    assert "API key: set" in page
    assert "different version" not in page


def test_a_scheduler_never_seen_is_pointed_out(alex):
    assert "Scheduler: never seen" in alex.get("/manage/").text


def test_different_versions_of_web_and_scheduler_are_pointed_out(alex):
    beat("scheduler", version="0.3.0")

    page = alex.get("/manage/").text

    assert f"The scheduler runs version 0.3.0, the web app {settings.NESTLOG_VERSION}" in page


def test_a_long_wait_for_the_scheduler_is_explained_on_the_house(alex):
    house = House.objects.create(title="Haus Eins")
    waiting = house.analyses.create(trigger="manual")
    Analysis.objects.filter(pk=waiting.pk).update(
        created_at=timezone.now() - dt.timedelta(minutes=3)
    )

    page = alex.get(f"/houses/{house.pk}/").text

    assert "Waiting for the scheduler, which has never been seen" in page


def test_a_short_wait_is_not_explained(alex):
    house = House.objects.create(title="Haus Eins")
    house.analyses.create(trigger="manual")

    assert "Waiting for the scheduler" not in alex.get(f"/houses/{house.pk}/").text


def test_failed_analyses_cost_nothing_unless_billed(alex, houses):
    eins, _ = houses
    now = timezone.now()
    analysis(eins, now, "0.22")
    analysis(eins, now, "0", state="failed")

    page = alex.get("/manage/").text

    assert "This month: $0,22 · 1 analysis<" in page
    assert f"{now:%B %Y} 1 $0,22" in text_between(page, 'id="per-month"', "</table>")
    assert "Haus Eins 1 $0,22" in text_between(page, 'id="per-house"', "</table>")


def test_a_billed_failure_counts_in_the_cost(alex, houses):
    eins, zwei = houses
    now = timezone.now()
    analysis(eins, now, "0.22")
    cut_off = analysis(zwei, now, "0", state="failed")
    Analysis.objects.filter(pk=cut_off.pk).update(
        model="claude-opus-5-5", input_tokens=60000, output_tokens=16000, cost_usd=Decimal("0.56")
    )

    page = alex.get("/manage/").text

    assert "This month: $0,78 · 1 analysis + 1 failed" in page
    assert "Haus Zwei 0 $0,56" in text_between(page, 'id="per-house"', "</table>")
    row = text_between(page, 'id="analyses"', "</table>")
    assert "Haus Zwei failed Opus 5.5 New listing data 60.000 / 16.000 $0,56" in row


# Numbers in Admin: thousands with a dot, decimals with a comma, dollars too


@pytest.mark.parametrize(
    ("value", "shown"),
    [("0", "$0,00"), ("0.006", "$0,006"), ("0.22", "$0,22"), ("1234.5", "$1.234,50")],
)
def test_dollars_use_the_same_separators_as_everything_else(value, shown):
    from nestlog.core.templatetags.nestlog import usd

    assert usd(Decimal(value)) == shown


def test_the_panels_have_room_between_them(alex):
    page = alex.get("/manage/").text

    assert '<div class="stack">' in page
