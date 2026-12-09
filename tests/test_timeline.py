"""The timeline on the house page: mails, status changes, votes and prices, newest first."""

import datetime as dt
import re

import pytest
from django.utils import timezone

from nestlog.core import documents
from nestlog.core.mail import fetch_mails
from nestlog.core.matching import assign
from nestlog.core.models import House, Mail, PricePoint, StatusChange, Vote
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db


def at(day, hour=12):
    return timezone.make_aware(dt.datetime(2026, 11, day, hour))


@pytest.fixture
def leni(settings, user):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    house = House.objects.create(title="Einfamilienhaus Leni")
    box = FakeMailbox()
    box.add(
        makler_reply(
            subject="Exposé - Einfamilienhaus Leni mit großem Garten und Blick ins Grüne",
            date=at(20),
        )
    )
    fetch_mails(box)
    documents.extract(Mail.objects.get())
    assign(Mail.objects.get(), house, Mail.Match.HAND)
    house.prices.create(date=dt.date(2026, 11, 10), price=579000, source=PricePoint.Source.FETCHER)
    house.prices.create(date=dt.date(2026, 11, 22), price=565000, source=PricePoint.Source.FETCHER)
    # nestlog moved it on by itself: Watching → Inquired → Documents received (the PDF)
    StatusChange.objects.filter(house=house).update(at=at(20, 13))
    change = StatusChange.objects.create(
        house=house,
        from_status="documents_received",
        to_status="viewing_scheduled",
        user=user,
        note="Sa 10:30",
    )
    StatusChange.objects.filter(pk=change.pk).update(at=at(24))
    vote = Vote.objects.create(
        house=house, user=user, value="maybe", reason="Ölheizung", status="viewing_scheduled"
    )
    Vote.objects.filter(pk=vote.pk).update(at=at(25))
    return house


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def timeline(client, house, query=""):
    page = client.get(f"/houses/{house.pk}/{query}").text
    start = page.index('id="timeline"')
    return page[start : page.index("</section>", start)]


# S1: one list, newest first


def test_everything_in_one_list_newest_first(alex, leni):
    entries = text(timeline(alex, leni))

    order = [
        "alex voted 🤔",
        "Documents received → Viewing scheduled",
        "Price lowered € 579.000 → € 565.000",
        "Watching → Inquired",
        "Maria Muster",
        "Price € 579.000",
    ]
    positions = [entries.index(item) for item in order]
    assert positions == sorted(positions)
    assert "Ölheizung" in entries and "Sa 10:30" in entries


def test_a_mail_is_one_line_that_opens_to_the_full_text(alex, leni):
    html = timeline(alex, leni)
    mail = html[html.index('class="tl mail') :]
    line = mail[: mail.index("</summary>")]

    assert "Maria Muster" in line
    assert 'class="subject"' in line  # shortened by CSS, the full subject in the title
    assert "20.11.2026" in line
    assert "📎" in line
    body = mail[mail.index("</summary>") :]
    assert "Anbei erhalten Sie das Exposé." in body
    assert "Not this house" in body


def test_nestlogs_own_steps_say_nestlog(alex, leni):
    entries = text(timeline(alex, leni))

    assert re.search(r"Watching → Inquired [\d.,: ]+ nestlog", entries)


# S2: filters


@pytest.mark.parametrize(
    ("chip", "shown", "hidden"),
    [
        ("mail", "Maria Muster", "Price lowered"),
        ("decisions", "alex voted", "Maria Muster"),
        ("price", "Price lowered", "alex voted"),
        ("notes", "Nothing here yet.", "Maria Muster"),
    ],
)
def test_a_filter_shows_only_its_kind(alex, leni, chip, shown, hidden):
    entries = text(timeline(alex, leni, f"?timeline={chip}"))

    assert shown in entries
    assert hidden not in entries


def test_the_chips_link_to_their_filter(alex, leni):
    html = timeline(alex, leni, "?timeline=mail")

    assert 'href="?timeline=mail#timeline" aria-current="true"' in html
    assert 'href="?#timeline"' in html  # All


# S3: no second copy, and "Not this house" still works


def test_the_mails_panel_and_the_history_list_are_gone(alex, leni):
    page = alex.get(f"/houses/{leni.pk}/").text

    assert 'id="mails"' not in page
    assert "history-list" not in page


def test_not_this_house_from_the_timeline(alex, leni):
    mail = Mail.objects.get()

    alex.post(f"/mails/{mail.pk}/unassign/")

    assert "Maria Muster" not in text(timeline(alex, leni, "?timeline=mail"))


# S4: the newest 30, then all


def test_after_30_entries_comes_show_all(alex, leni):
    for n in range(40):
        leni.prices.create(
            date=dt.date(2026, 1, 1) + dt.timedelta(days=n), price=500000 + n, source="manual"
        )

    html = timeline(alex, leni)
    assert html.count('class="tl ') == 30
    total = 48  # 40 prices + 2 more prices + 1 mail + 3 status changes + 1 vote + added
    assert f"Show all ({total})" in text(html)

    assert timeline(alex, leni, "?all=1").count('class="tl ') == total
