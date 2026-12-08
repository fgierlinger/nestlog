import pytest

from nestlog.core.mail import fetch_mails
from nestlog.core.models import Mail
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply, willhaben_copy

pytestmark = pytest.mark.django_db


@pytest.fixture
def mailbox():
    return FakeMailbox()


def test_new_mails_are_stored_as_eml_with_their_headers(mailbox, data_dir):
    mailbox.add(willhaben_copy())
    raw = makler_reply()
    mailbox.add(raw)

    assert fetch_mails(mailbox) == 2

    reply = Mail.objects.get(message_id="<2002.77@immo.example>")
    assert reply.sender == "Maria Muster | Muster Immobilien <muster@immo.example>"
    assert reply.to == INQUIRY_ADDRESS
    assert reply.subject == 'Anfrage zum Objekt "Haus mit Garten in Beispielsdorf"'
    assert f"{reply.date:%d.%m.%Y %H:%M}" == "26.11.2026 07:57"
    assert reply.house is None
    assert (data_dir / reply.file.name).read_bytes() == raw


def test_a_second_check_only_fetches_new_mails(mailbox):
    mailbox.add(willhaben_copy())
    fetch_mails(mailbox)
    mailbox.add(makler_reply())
    mailbox.fetched.clear()

    assert fetch_mails(mailbox) == 1

    assert mailbox.fetched == [2]
    assert Mail.objects.count() == 2


def test_a_rebuilt_folder_does_not_store_mails_twice(mailbox):
    mailbox.add(willhaben_copy())
    fetch_mails(mailbox)
    rebuilt = FakeMailbox(uidvalidity=2)  # e.g. Bridge set up again: new UIDs
    rebuilt.add(makler_reply())
    rebuilt.add(willhaben_copy())

    assert fetch_mails(rebuilt) == 1

    assert Mail.objects.count() == 2


def test_a_mail_without_message_id_is_still_stored_once(mailbox):
    raw = willhaben_copy().replace(b"Message-ID: <1001.42@willhaben.at>\n", b"")
    mailbox.add(raw)
    fetch_mails(mailbox)
    rebuilt = FakeMailbox(uidvalidity=2)
    rebuilt.add(raw)

    assert fetch_mails(rebuilt) == 0
    assert Mail.objects.count() == 1


def test_mails_from_the_inquiry_address_are_outgoing(mailbox, settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    mailbox.add(makler_reply())
    mailbox.add(makler_reply(sender=f"Alex <{INQUIRY_ADDRESS.upper()}>", message_id="<3@x>"))

    fetch_mails(mailbox)

    assert Mail.objects.get(message_id="<2002.77@immo.example>").direction == "in"
    assert Mail.objects.get(message_id="<3@x>").direction == "out"
