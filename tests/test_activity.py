"""The Activity tab: what happened across all houses, newest first, what is new to you, and
the warnings from Admin on top."""

import datetime as dt
import re

import pytest
from django.utils import timezone

from nestlog.core import backup, health, intake
from nestlog.core.models import (
    Analysis,
    House,
    JobRun,
    Mail,
    MailboxState,
    PricePoint,
    StatusChange,
    Vote,
)

pytestmark = pytest.mark.django_db


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def feed(client, query=""):
    page = client.get(f"/activity/{query}").text
    start = page.index('id="activity"')
    return page[start : page.index("</main>", start)]


def ago(**delta):
    return timezone.now() - dt.timedelta(**delta)


def vote(house, user, value="up", when=None):
    made = Vote.objects.create(house=house, user=user, value=value, status=house.status)
    if when:
        Vote.objects.filter(pk=made.pk).update(at=when)
    return made


@pytest.fixture
def sam_user(sam, django_user_model):
    return django_user_model.objects.get(username="sam")


@pytest.fixture
def two_houses(user):
    leni = House.objects.create(title="Haus Leni")
    wald = House.objects.create(title="Waldhaus")
    leni.prices.create(date=dt.date(2026, 11, 10), price=579000, source=PricePoint.Source.FETCHER)
    wald.prices.create(date=dt.date(2026, 11, 12), price=420000, source=PricePoint.Source.FETCHER)
    leni.prices.create(date=dt.date(2026, 11, 14), price=565000, source=PricePoint.Source.FETCHER)
    return leni, wald


# A1: one feed for all houses


def test_events_of_all_houses_newest_first_with_their_house(alex, two_houses):
    entries = text(feed(alex))

    order = [
        "Haus Leni Price lowered € 579.000 → € 565.000",
        "Waldhaus Price € 420.000",
        "Haus Leni Price € 579.000",
    ]
    positions = [entries.index(item) for item in order]
    assert positions == sorted(positions)


def test_each_line_opens_the_house_at_its_timeline(alex, two_houses):
    leni, _ = two_houses

    assert f'href="/houses/{leni.pk}/#timeline"' in feed(alex)


def test_a_price_without_change_stays_out_of_the_feed_but_not_the_timeline(alex, two_houses):
    leni, _ = two_houses
    leni.prices.create(date=dt.date(2026, 11, 15), price=565000, source=PricePoint.Source.FETCHER)

    assert "Price confirmed" not in feed(alex)
    assert "Price confirmed" in alex.get(f"/houses/{leni.pk}/").text


def test_days_have_headers(alex, user):
    house = House.objects.create(title="Haus Leni")
    vote(house, user, when=ago(minutes=1))
    vote(house, user, when=ago(days=1))
    vote(house, user, when=ago(days=3))

    entries = text(feed(alex))

    three_days = timezone.localtime(ago(days=3))
    assert "Today" in entries and "Yesterday" in entries
    assert f"{three_days:%a %d.%m.}" in entries


def test_unassigned_mails_stay_in_the_inbox(alex):
    Mail.objects.create(
        message_id="<a@example.org>", file="mails/a.eml", subject="Neues Angebot", date=ago(hours=1)
    )

    assert "Neues Angebot" not in feed(alex)


def test_a_rejected_house_is_greyed_out(alex, two_houses):
    leni, _ = two_houses
    leni.status = House.Status.REJECTED
    leni.save()

    assert re.search(
        rf'<a class="act[^"]* rejected" href="/houses/{leni.pk}/#timeline"', feed(alex)
    )


# A2: new houses, analyses and offline listings, in the feed and the house timeline


def test_a_house_added_by_hand_says_who(alex):
    alex.post("/houses/new/", {"title": "Haus am See", "status": "watching"})
    house = House.objects.get()

    assert "Haus am See House added alex" in text(feed(alex))
    assert "House added" in text(alex.get(f"/houses/{house.pk}/").text)


def test_a_house_nestlog_made_from_a_mail_says_so(alex):
    mail = Mail.objects.create(
        message_id="<b@example.org>", file="mails/b.eml", subject="Haus in Graz", date=ago(hours=1)
    )

    intake.house_for_mail(mail, timezone.localdate())

    assert "House added from a mail nestlog" in text(feed(alex))


def test_finished_and_failed_analyses(alex, user):
    house = House.objects.create(title="Haus Leni")
    Analysis.objects.create(
        house=house,
        trigger="manual",
        requested_by=user,
        state=Analysis.State.DONE,
        version=2,
        verdict="+",
        verdict_reason="Passt gut.",
        finished_at=ago(hours=2),
    )
    Analysis.objects.create(
        house=house,
        trigger="auto",
        state=Analysis.State.FAILED,
        error="The answer was too long and got cut off.",
        finished_at=ago(hours=1),
    )
    Analysis.objects.create(house=house, trigger="auto")  # still waiting: not an event

    entries = text(feed(alex))

    assert "Analysis failed nestlog" in entries
    assert "The answer was too long" in entries
    assert "Analysis v2: fits alex" in entries
    assert "Passt gut." in entries
    assert entries.count("Analysis") == 2


def test_an_offline_listing(alex):
    house = House.objects.create(title="Haus Leni")
    house.listings.create(
        url="https://www.willhaben.at/iad/1", willhaben_id="1", offline_since=dt.date(2026, 12, 1)
    )

    assert "Haus Leni Listing offline willhaben" in text(feed(alex))


# A3: what is new to you


def test_what_the_other_one_and_nestlog_did_is_new(alex, sam_user, user):
    house = House.objects.create(title="Haus Leni")
    alex.get("/activity/")  # read up to now

    vote(house, sam_user)
    StatusChange.objects.create(house=house, from_status="watching", to_status="inquired")
    vote(house, user)  # your own: never new

    assert re.search(r'Activity <span class="count[^"]*"[^>]*>2</span>', alex.get("/").text)
    html = feed(alex)
    assert html.count('class="act new') == 2
    assert not re.search(r"Activity <span class=\"count[^>]*>\d", alex.get("/").text)  # read now


def test_a_new_account_starts_with_nothing_new(alex, two_houses):
    assert not re.search(r"Activity <span class=\"count[^>]*>\d", alex.get("/").text)


def test_a_mail_fetched_late_is_still_new(alex):
    house = House.objects.create(title="Haus Leni")
    alex.get("/activity/")
    Mail.objects.create(
        message_id="<c@example.org>",
        file="mails/c.eml",
        subject="Besichtigung",
        sender="Maria Muster <maria@example.org>",
        date=ago(days=3),  # sent days ago, fetched now
        house=house,
    )

    assert re.search(r'Activity <span class="count[^"]*"[^>]*>1</span>', alex.get("/").text)


# A4: filters and length


@pytest.mark.parametrize(
    ("chip", "shown", "hidden"),
    [("price", "Price lowered", "voted"), ("decisions", "voted", "Price lowered")],
)
def test_a_filter_shows_only_its_kind(alex, two_houses, user, chip, shown, hidden):
    vote(two_houses[0], user)

    html = feed(alex, f"?group={chip}")

    assert shown in html and hidden not in html
    assert f'href="?group={chip}" aria-current="true"' in html


def test_after_50_comes_show_more(alex, user):
    house = House.objects.create(title="Haus Leni")
    for n in range(60):
        vote(house, user, when=ago(minutes=n + 1))

    assert feed(alex).count('class="act') == 50
    assert "Show more" in feed(alex)
    assert feed(alex, "?shown=100").count('class="act') == 61  # and "House added"
    assert "Show more" not in feed(alex, "?shown=100")


# A5: Admin's warnings on top


@pytest.fixture
def healthy(monkeypatch, settings):
    settings.IMAP_HOST = "imap.example.org"
    health.beat("scheduler")
    JobRun.objects.create(name=backup.JOB, last_success=timezone.now())
    monkeypatch.setattr(
        backup, "storage", lambda: {"free": 50e9, "total": 100e9, "used": 1e6, "low": False}
    )


def test_no_warnings_no_box(alex, healthy):
    assert "warnings" not in feed(alex)
    assert "Activity <span" not in alex.get("/").text


def test_admins_warnings_show_on_top(alex, healthy, monkeypatch):
    monkeypatch.setattr(
        backup, "storage", lambda: {"free": 1e9, "total": 100e9, "used": 1e6, "low": True}
    )
    JobRun.objects.filter(name=backup.JOB).update(last_success=ago(days=3))
    state = MailboxState.load()
    state.error = "Login failed."
    state.save()

    html = feed(alex)
    warnings = text(html[html.index('class="warnings') : html.index("</section>")])
    assert "Little space left" in warnings
    assert "nightly database snapshot is missing" in warnings
    assert "Mail: Login failed." in warnings
    assert 'href="/manage/"' in html
    assert re.search(r'Activity <span class="count warn"', alex.get("/").text)
