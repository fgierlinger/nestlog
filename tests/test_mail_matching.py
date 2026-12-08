"""Slice 5b: mails find their house by themselves; a house's status follows its mails."""

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest

from nestlog.core.models import Analysis, House, Mail
from nestlog.core.scheduler import tick
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply, willhaben_copy
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")
BY_CODE = "https://www.willhaben.at/iad/object?adId=1234567890"
NOW = dt.datetime(2026, 11, 27, 9, 0, tzinfo=VIENNA)  # a day after the sample mails


@pytest.fixture
def mailbox(settings, monkeypatch):
    settings.IMAP_HOST = "bridge"
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    box = FakeMailbox()
    monkeypatch.setattr("nestlog.core.mail.get_mailbox", lambda: box)
    return box


@pytest.fixture
def check(mailbox):
    """One mail check, five minutes after the previous one."""
    clock = [NOW]

    def run(*raws):
        for raw in raws:
            mailbox.add(raw)
        tick(clock[0])
        clock[0] += dt.timedelta(minutes=5)

    return run


@pytest.fixture
def online(willhaben):
    willhaben[BY_CODE] = (200, listing_page(photos=[]).encode())
    willhaben[URL] = (200, listing_page(photos=[]).encode())
    return willhaben


def mail(message_id):
    return Mail.objects.get(message_id=message_id)


def watched(alex, url=URL):
    return House.objects.get(
        pk=alex.post("/houses/new/link/", {"url": url})["Location"].split("/")[2]
    )


def house(title, status=House.Status.INQUIRED):
    return House.objects.create(title=title, status=status)


# S1: the rules


def test_a_willhaben_code_finds_its_house(alex, online, check):
    known = watched(alex)

    check(willhaben_copy(code="1234567890"))

    assert mail("<1001.42@willhaben.at>").house == known
    assert mail("<1001.42@willhaben.at>").matched_by == "code"


def test_a_reply_finds_the_house_of_the_mail_it_answers(check):
    leni = house("Bungalow mit Pool")
    check(makler_reply(subject="Unterlagen", message_id="<first@immo.example>"))
    Mail.objects.filter(message_id="<first@immo.example>").update(house=leni)

    check(
        makler_reply(
            subject="Re: Besichtigung",
            message_id="<second@x>",
            sender="Neu <neu@x.example>",
            in_reply_to="<first@immo.example>",
        )
    )

    assert mail("<second@x>").house == leni
    assert mail("<second@x>").matched_by == "reply"


@pytest.mark.parametrize(
    "subject",
    [
        "Exposé - Einfamilienhaus Leni",
        'Anfrage zum Objekt "Einfamilienhaus Leni - Ein Zuhause mit vielen Möglichkeiten"',
    ],
)
def test_the_listing_title_in_the_subject_finds_the_house(check, subject):
    leni = house("Einfamilienhaus Leni - Ein Zuhause mit vielen Möglichkeiten")
    house("Bungalow mit Pool")

    check(makler_reply(subject=subject))

    assert mail("<2002.77@immo.example>").house == leni
    assert mail("<2002.77@immo.example>").matched_by == "title"


def test_two_houses_with_that_title_leave_the_mail_in_the_inbox(check):
    house("Einfamilienhaus Leni")
    house("Einfamilienhaus Leni - Neubau")

    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))

    assert mail("<2002.77@immo.example>").house is None


def test_the_title_rule_ignores_rejected_houses(check):
    house("Einfamilienhaus Leni", status=House.Status.REJECTED)

    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))

    assert mail("<2002.77@immo.example>").house is None


def test_a_known_makler_with_one_active_house_finds_it(check):
    pool = house("Bungalow mit Pool")
    house("Altes Haus", status=House.Status.REJECTED)
    check(makler_reply(subject="Unterlagen", message_id="<old@immo.example>"))
    Mail.objects.filter(message_id="<old@immo.example>").update(house=pool)

    check(
        makler_reply(subject="Termin am Samstag", message_id="<new@immo.example>", in_reply_to="")
    )

    assert mail("<new@immo.example>").house == pool
    assert mail("<new@immo.example>").matched_by == "makler"


def test_a_known_makler_with_two_active_houses_is_no_match(check):
    for title, message_id in [
        ("Bungalow mit Pool", "<a@immo.example>"),
        ("Reihenhaus", "<b@immo.example>"),
    ]:
        check(makler_reply(subject=title, message_id=message_id))
        Mail.objects.filter(message_id=message_id).update(house=house(title))

    check(
        makler_reply(subject="Termin am Samstag", message_id="<new@immo.example>", in_reply_to="")
    )

    assert mail("<new@immo.example>").house is None


# S2: willhaben mails and new houses


def test_a_willhaben_mail_creates_a_new_house_from_its_listing(online, check):
    check(willhaben_copy(code="1234567890", date=NOW - dt.timedelta(days=1)))

    new = House.objects.get()
    assert new.title == "Haus mit Garten in Beispielsdorf"
    assert new.status == House.Status.INQUIRED
    assert new.listings.get().willhaben_id == "1234567890"
    assert mail("<1001.42@willhaben.at>").house == new
    assert new.analyses.get().trigger == Analysis.Trigger.AUTO


def test_a_willhaben_mail_for_a_house_created_before_is_assigned_to_it(alex, online, check):
    known = watched(alex)
    online.requests.clear()

    check(willhaben_copy(code="1234567890"))

    assert House.objects.count() == 1
    assert mail("<1001.42@willhaben.at>").house == known
    assert BY_CODE not in online.requests  # the listing is not read again for the mail


def test_a_willhaben_mail_for_a_listing_no_longer_online_starts_no_analysis(willhaben, check):
    willhaben[BY_CODE] = (404, b"gone")

    check(willhaben_copy(code="1234567890", date=NOW - dt.timedelta(days=1)))

    new = House.objects.get()
    assert new.title == "Haus mit Garten in Beispielsdorf"
    assert new.address == "2511 Beispielsdorf"
    assert new.current_price == 554000
    assert new.listings.get().offline_since is not None
    assert not new.analyses.exists()


def test_an_old_mail_creates_the_house_without_an_analysis(online, check, settings):
    check(willhaben_copy(code="1234567890", date=NOW - dt.timedelta(days=15)))

    assert House.objects.get().listings.get().latest_snapshot is not None
    assert not Analysis.objects.exists()


def test_the_age_limit_for_analyses_is_a_setting(online, check, settings):
    settings.MAIL_ANALYSIS_MAX_AGE_DAYS = 30

    check(willhaben_copy(code="1234567890", date=NOW - dt.timedelta(days=15)))

    assert Analysis.objects.count() == 1


# S3: the status follows the mails


def history(client, pk):
    """The status steps in the timeline, as "who: from → to"."""
    page = client.get(f"/houses/{pk}/?timeline=decisions").text
    steps = re.findall(
        r'<div class="tl status">.*?<b>(.*?)</b>.*?<div class="small muted">(.*?)</div>', page, re.S
    )
    return [f"{who}: {title}" for title, who in steps]


def test_the_first_mail_moves_a_watched_house_to_inquired(alex, online, check):
    known = watched(alex)

    check(willhaben_copy(code="1234567890"))

    known.refresh_from_db()
    assert known.status == House.Status.INQUIRED
    assert "nestlog: Watching → Inquired" in history(alex, known.pk)


def test_a_mail_with_a_pdf_moves_on_to_documents_received(alex, check):
    leni = house("Einfamilienhaus Leni", status=House.Status.WATCHING)

    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))

    leni.refresh_from_db()
    assert leni.status == House.Status.DOCUMENTS_RECEIVED
    steps = history(alex, leni.pk)
    assert "nestlog: Inquired → Documents received" in steps
    assert "nestlog: Watching → Inquired" in steps


def test_assigning_by_hand_moves_the_status_too(alex, check):
    leni = house("Ganz anderer Titel", status=House.Status.WATCHING)
    check(makler_reply())

    alex.post(f"/mails/{mail('<2002.77@immo.example>').pk}/assign/", {"house": leni.pk})

    leni.refresh_from_db()
    assert leni.status == House.Status.DOCUMENTS_RECEIVED


def test_a_new_house_from_a_mail_with_a_pdf_has_documents(alex, check):
    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))

    alex.post(f"/mails/{mail('<2002.77@immo.example>').pk}/house/")

    assert House.objects.get().status == House.Status.DOCUMENTS_RECEIVED


@pytest.mark.parametrize("status", [House.Status.VIEWING_SCHEDULED, House.Status.REJECTED])
def test_houses_further_along_or_rejected_keep_their_status(alex, check, status):
    leni = house("Ganz anderer Titel", status=status)
    check(makler_reply())

    alex.post(f"/mails/{mail('<2002.77@immo.example>').pk}/assign/", {"house": leni.pk})

    leni.refresh_from_db()
    assert leni.status == status


def test_a_mail_without_pdf_stops_at_inquired(alex, check):
    leni = house("Einfamilienhaus Leni", status=House.Status.WATCHING)

    check(makler_reply(subject="Exposé - Einfamilienhaus Leni", attachments=()))

    leni.refresh_from_db()
    assert leni.status == House.Status.INQUIRED


# S4: waiting mails are tried again; "Not this house" sticks


def test_a_waiting_mail_finds_its_house_once_it_exists(check):
    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))
    assert mail("<2002.77@immo.example>").house is None

    leni = house("Einfamilienhaus Leni")
    check()

    assert mail("<2002.77@immo.example>").house == leni


def test_a_mail_sent_back_with_not_this_house_stays_in_the_inbox(alex, check):
    house("Einfamilienhaus Leni")
    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))
    wrong = mail("<2002.77@immo.example>")

    alex.post(f"/mails/{wrong.pk}/unassign/")
    check()

    assert mail("<2002.77@immo.example>").house is None
    assert "Exposé - Einfamilienhaus Leni" in alex.get("/inbox/").text


# S5: the house page says how a mail got there


def test_the_house_page_says_how_each_mail_was_matched(alex, check):
    leni = house("Einfamilienhaus Leni")
    check(makler_reply(subject="Exposé - Einfamilienhaus Leni"))
    check(
        makler_reply(
            subject="Ganz anders",
            message_id="<hand@x>",
            sender="Andere <a@b.example>",
            in_reply_to="",
        )
    )
    alex.post(f"/mails/{mail('<hand@x>').pk}/assign/", {"house": leni.pk})

    page = alex.get(f"/houses/{leni.pk}/").text

    assert "matched by title" in page
    assert "assigned by alex" in page
    assert "Not this house" in page
