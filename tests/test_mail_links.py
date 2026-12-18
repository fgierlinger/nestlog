"""The links of a mail: an HTML mail's links are listed under its text, since the text
alone loses them; web addresses written out in a plain mail can be clicked."""

import datetime as dt
from email.message import EmailMessage
from email.utils import format_datetime
from zoneinfo import ZoneInfo

import pytest

from nestlog.core.mail_text import mail_links
from nestlog.core.models import Mail, MailboxState
from nestlog.core.scheduler import tick
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db

NOW = dt.datetime(2026, 11, 27, 9, 0, tzinfo=ZoneInfo("Europe/Vienna"))
LISTING = "https://www.willhaben.at/iad/object?adId=1234567890&at_campaign=mail"


@pytest.fixture
def check(settings, monkeypatch):
    settings.IMAP_HOST = "bridge"
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    box = FakeMailbox()
    monkeypatch.setattr("nestlog.core.mail.get_mailbox", lambda: box)
    clock = [NOW]

    def run(*raws):
        for raw in raws:
            box.add(raw)
        tick(clock[0])
        clock[0] += dt.timedelta(minutes=5)

    return run


def html_mail(body: str) -> bytes:
    return makler_reply(attachments=(), extra=body)


def plain_mail(text: str) -> bytes:
    mail = EmailMessage()
    mail["From"] = "Maria Muster <muster@immo.example>"
    mail["To"] = INQUIRY_ADDRESS
    mail["Subject"] = "Besichtigung"
    mail["Date"] = format_datetime(dt.datetime(2026, 11, 26, 7, 57, tzinfo=dt.UTC))
    mail["Message-ID"] = "<plain.1@immo.example>"
    mail.set_content(text)
    return bytes(mail)


def links_of(raw: bytes) -> list[dict]:
    from email import policy
    from email.parser import BytesParser

    return mail_links(BytesParser(policy=policy.default).parsebytes(raw))


# Which links


def test_the_links_of_an_html_mail_with_their_text():
    raw = html_mail(
        f'Zur <a href="{LISTING}">Anzeige &quot;Haus Leni&quot;</a> oder '
        '<a href="mailto:office@immo.example">office@immo.example</a>'
    )

    assert links_of(raw) == [
        {"text": 'Anzeige "Haus Leni"', "url": LISTING},
        {"text": "office@immo.example", "url": "mailto:office@immo.example"},
    ]


def test_a_link_without_text_is_named_by_its_site():
    raw = html_mail('<a href="https://www.facebook.com/muster"><img src="cid:fb"></a>')

    assert links_of(raw) == [{"text": "www.facebook.com", "url": "https://www.facebook.com/muster"}]


def test_a_link_shown_twice_is_listed_once():
    raw = html_mail(f'<a href="{LISTING}">Haus Leni</a> <a href="{LISTING}"><img src="x"></a>')

    assert links_of(raw) == [{"text": "Haus Leni", "url": LISTING}]


def test_only_web_mail_and_phone_links_are_kept():
    raw = html_mail(
        '<a href="javascript:alert(1)">bad</a> <a href="#top">top</a> '
        '<a href="cid:logo">logo</a> <a href="/relative">relative</a> '
        '<a href="tel:+43 664 1234567">Anrufen</a>'
    )

    assert links_of(raw) == [{"text": "Anrufen", "url": "tel:+43 664 1234567"}]


def test_a_plain_mail_has_no_link_list():
    assert links_of(plain_mail("Siehe https://immo.example/haus")) == []


# Where they show


def test_the_links_are_listed_under_the_mail(alex, check):
    check(html_mail(f'Zur <a href="{LISTING}">Anzeige</a>'))

    inbox = alex.get("/inbox/").text

    links = inbox[inbox.index('class="mail-links') :]
    assert (
        f'<a href="{LISTING.replace("&", "&amp;")}" target="_blank" rel="noopener noreferrer">'
        "Anzeige</a>" in links
    )
    assert "www.willhaben.at" in links


def test_the_links_show_on_the_house_page_too(alex, check):
    from nestlog.core.models import House

    leni = House.objects.create(title="Haus Leni", status=House.Status.INQUIRED)
    check(html_mail(f'Zur <a href="{LISTING}">Anzeige</a>'))
    Mail.objects.update(house=leni)

    page = alex.get(f"/houses/{leni.pk}/").text
    edit = alex.get(f"/houses/{leni.pk}/edit/").text

    for html in (page, edit):
        assert f'href="{LISTING.replace("&", "&amp;")}" target="_blank"' in html


def test_the_text_itself_stays_as_it_was(check):
    check(html_mail(f'Zur <a href="{LISTING}">Anzeige</a>'))

    assert "adId" not in Mail.objects.get().text  # matching and the analysis read the text


def test_web_addresses_in_a_plain_mail_can_be_clicked(alex, check):
    check(plain_mail("Die Unterlagen: https://immo.example/haus-leni\nLG Maria"))

    inbox = alex.get("/inbox/").text

    assert '<a href="https://immo.example/haus-leni"' in inbox
    assert 'class="mail-links' not in inbox


def test_mails_stored_before_get_their_links_at_the_next_check(check):
    check(html_mail(f'<a href="{LISTING}">Anzeige</a>'))
    Mail.objects.update(links=None)
    MailboxState.objects.update(last_attempt=None)

    check()

    assert Mail.objects.get().links == [{"text": "Anzeige", "url": LISTING}]
