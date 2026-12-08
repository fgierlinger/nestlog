import datetime as dt

import pytest

from nestlog.core.mail import fetch_mails
from nestlog.core.models import House, Mail
from tests.mail_samples import FakeMailbox, makler_reply, willhaben_copy

pytestmark = pytest.mark.django_db


@pytest.fixture
def mails():
    mailbox = FakeMailbox()
    mailbox.add(willhaben_copy())
    mailbox.add(makler_reply())
    fetch_mails(mailbox)


def test_unassigned_mails_are_listed_newest_first(alex, mails):
    page = alex.get("/inbox/").text

    reply = page.index("Anfrage zum Objekt &quot;Haus mit Garten in Beispielsdorf&quot;")
    copy = page.index("Anfrage zu Haus mit Garten in Beispielsdorf (no-reply@willhaben.at)")
    assert reply < copy
    assert "Maria Muster | Muster Immobilien" in page
    assert "26.11.2026" in page


def test_html_mails_are_shown_as_readable_text(alex, mails):
    page = alex.get("/inbox/").text

    assert "Willhaben-Code: 1234567890" in page
    assert "Größtes Anzeigenportal Österreichs" in page
    assert "color: #333" not in page  # the <style> block is not text
    assert "vielen Dank für Ihr Interesse. Anbei erhalten Sie das Exposé." in page


def test_the_nav_counts_unassigned_mails(alex, mails):
    assert 'Inbox <span class="count">2</span>' in alex.get("/").text


def test_an_empty_inbox_says_so(alex):
    page = alex.get("/inbox/").text

    assert "No mails waiting." in page
    assert 'class="count"' not in page


def test_a_mail_assigned_to_a_house_moves_to_its_timeline(alex, mails):
    house = House.objects.create(title="Haus mit Garten")
    other = House.objects.create(title="Bungalow")
    mail = Mail.objects.get(message_id="<2002.77@immo.example>")
    assert f'<option value="{other.pk}">Bungalow</option>' in alex.get("/inbox/").text

    response = alex.post(f"/mails/{mail.pk}/assign/", {"house": house.pk})

    assert response.status_code == 302
    assert "Anfrage zum Objekt &quot;Haus mit Garten" not in alex.get("/inbox/").text
    page = alex.get(f"/houses/{house.pk}/").text
    assert 'id="timeline"' in page
    assert "Anfrage zum Objekt &quot;Haus mit Garten in Beispielsdorf&quot;" in page
    assert "Anbei erhalten Sie das Exposé." in page
    assert 'Inbox <span class="count">1</span>' in page


def test_assigning_needs_a_house(alex, mails):
    mail = Mail.objects.first()

    alex.post(f"/mails/{mail.pk}/assign/", {"house": ""})

    mail.refresh_from_db()
    assert mail.house is None


def test_mails_on_the_house_page_are_newest_first(alex):
    house = House.objects.create(title="Haus")
    mailbox = FakeMailbox()
    mailbox.add(makler_reply(subject="Erste", message_id="<a@x>"))
    later = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)
    mailbox.add(makler_reply(subject="Zweite", message_id="<b@x>", date=later))
    fetch_mails(mailbox)
    Mail.objects.update(house=house)

    page = alex.get(f"/houses/{house.pk}/").text

    assert page.index("Zweite") < page.index("Erste")
