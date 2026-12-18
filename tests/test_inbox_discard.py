"""Mails that are about no house (willhaben's newsletters, tips, ads) are put in the
bin from the Inbox: gone from it and never matched, but kept and restorable."""

import re

import pytest

from nestlog.core import matching
from nestlog.core.mail import fetch_mails
from nestlog.core.models import House, Mail
from tests.mail_samples import FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db


def receive(raw):
    mailbox = FakeMailbox()
    mailbox.add(raw)
    fetch_mails(mailbox)
    return Mail.objects.order_by("-id").first()


def inbox(client):
    page = client.get("/inbox/").text
    return page[page.index("<h1>Inbox") : page.index("</main>")]


@pytest.fixture
def newsletter():
    return receive(makler_reply(subject="Ihre Suchagent-Tipps der Woche", message_id="<n@x>"))


def test_the_inbox_offers_a_bin_for_each_mail(alex, newsletter):
    html = inbox(alex)

    assert f'action="/mails/{newsletter.pk}/discard/"' in html
    assert 'aria-label="Not about a house: discard"' in html


def test_a_discarded_mail_leaves_the_inbox_and_its_count(alex, user, newsletter):
    alex.post(f"/mails/{newsletter.pk}/discard/")

    newsletter.refresh_from_db()
    assert newsletter.discarded_at is not None and newsletter.discarded_by == user
    html = inbox(alex)
    assert "No mails waiting." in html
    assert not re.search(r'Inbox <span class="count"', alex.get("/").text)


def test_a_discarded_mail_is_never_matched(alex, newsletter):
    House.objects.create(title="Ihre Suchagent-Tipps der Woche")  # its title is in the subject
    alex.post(f"/mails/{newsletter.pk}/discard/")

    matching.match_waiting(newsletter.date)

    newsletter.refresh_from_db()
    assert newsletter.house is None


def test_discarded_mails_can_be_looked_at_and_restored(alex, newsletter):
    alex.post(f"/mails/{newsletter.pk}/discard/")
    html = inbox(alex)
    folded = html[html.index('<details class="more discarded') :]
    assert "Discarded (1)" in folded and "Ihre Suchagent-Tipps der Woche" in folded

    alex.post(f"/mails/{newsletter.pk}/restore/")

    newsletter.refresh_from_db()
    assert newsletter.discarded_at is None
    assert "Discarded" not in inbox(alex)


def test_discarding_needs_a_post(alex, newsletter):
    alex.get(f"/mails/{newsletter.pk}/discard/")

    newsletter.refresh_from_db()
    assert newsletter.discarded_at is None
