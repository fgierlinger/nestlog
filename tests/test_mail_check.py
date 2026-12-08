import datetime as dt
import hashlib
import imaplib
import ssl
from zoneinfo import ZoneInfo

import pytest

from nestlog.core.mail import (
    CertificateMismatch,
    FolderNotFound,
    StartTlsMissing,
    check_certificate,
    tls_context,
)
from nestlog.core.models import Analysis, House
from nestlog.core.scheduler import tick
from tests.mail_samples import FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")
CERT = b"an invented DER certificate"
PIN = "sha256:" + ":".join(f"{b:02X}" for b in hashlib.sha256(CERT).digest())


def at(hour, minute=0):
    return dt.datetime(2026, 12, 8, hour, minute, tzinfo=VIENNA)


class CountingMailbox(FakeMailbox):
    def __init__(self):
        super().__init__()
        self.checks = 0

    def __enter__(self):
        self.checks += 1
        return super().__enter__()


@pytest.fixture
def mailbox(settings, monkeypatch):
    settings.IMAP_HOST = "bridge"
    box = CountingMailbox()
    monkeypatch.setattr("nestlog.core.mail.get_mailbox", lambda: box)
    return box


def mail_line(client):
    page = client.get("/manage/").text
    start = page.index("Mail:")
    return page[start : page.index("</p>", start)]


# S4: the certificate


def test_a_pinned_certificate_must_match():
    check_certificate(CERT, PIN)
    check_certificate(CERT, PIN.removeprefix("sha256:").replace(":", "").lower())

    with pytest.raises(CertificateMismatch) as refused:
        check_certificate(b"someone else's certificate", PIN)

    seen = hashlib.sha256(b"someone else's certificate").hexdigest()[:8].upper()
    assert f"sha256:{seen[:2]}:{seen[2:4]}" in str(refused.value)


def test_certificates_are_verified_unless_pinned_or_switched_off(settings):
    assert tls_context().verify_mode == ssl.CERT_REQUIRED

    settings.IMAP_TLS_FINGERPRINT = PIN
    assert tls_context().verify_mode == ssl.CERT_NONE  # the pin is checked instead

    settings.IMAP_TLS_FINGERPRINT = ""
    settings.IMAP_TLS_VERIFY = False
    assert tls_context().verify_mode == ssl.CERT_NONE


# S5: the schedule


def test_mail_is_checked_every_five_minutes(mailbox):
    for minute in [0, 1, 4, 5, 9, 10]:
        tick(at(10, minute))

    assert mailbox.checks == 3


def test_without_a_mail_server_nothing_is_checked(mailbox, settings, alex):
    settings.IMAP_HOST = ""

    tick(at(10))

    assert mailbox.checks == 0
    assert "Mail: not set up" in mail_line(alex)


def test_a_failed_mail_check_does_not_stop_the_analyses(mailbox, analyst, alex):
    mailbox.error = ConnectionRefusedError(111, "Connection refused")
    house = House.objects.create(title="Haus")
    house.analyses.create(trigger=Analysis.Trigger.MANUAL)

    tick(at(10))

    assert house.analyses.get().state == Analysis.State.DONE


# S6: the Admin line


def test_admin_shows_the_last_check_and_the_counts(mailbox, alex):
    mailbox.add(makler_reply(subject="Unterlagen", message_id="<a@x>"))
    mailbox.add(makler_reply(subject="Termin", message_id="<b@x>"))
    tick(at(10))

    assert "Mail: last check 08.12.2026 10:00 · 2 mails · 2 unassigned" in mail_line(alex)


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ConnectionRefusedError(111, "Connection refused"), "Cannot reach the mail server"),
        (imaplib.IMAP4.error("AUTHENTICATIONFAILED"), "Sign-in failed: AUTHENTICATIONFAILED"),
        (CertificateMismatch("sha256:AB:CD"), "sha256:AB:CD"),
        (FolderNotFound("Folder 'nestlog' not found"), "Folder &#x27;nestlog&#x27; not found"),
        (StartTlsMissing(), "The mail server does not offer STARTTLS"),
    ],
    ids=["unreachable", "sign-in", "certificate", "folder", "starttls"],
)
def test_admin_shows_why_a_check_failed_until_one_works(mailbox, alex, error, shown):
    tick(at(10))
    mailbox.error = error

    tick(at(10, 5))

    line = mail_line(alex)
    assert "last check 08.12.2026 10:00" in line
    assert shown in line

    mailbox.error = None
    tick(at(10, 10))

    assert shown not in mail_line(alex)
