"""Invented mails in the shape of real ones: a willhaben inquiry copy and a makler reply."""

import datetime as dt
from email.message import EmailMessage
from email.utils import format_datetime

INQUIRY_ADDRESS = "inquiries@example.org"


def willhaben_copy(
    code="1234567890",
    title="Haus mit Garten in Beispielsdorf",
    message_id="<1001.42@willhaben.at>",
    date=dt.datetime(2026, 11, 25, 16, 43, tzinfo=dt.UTC),
) -> bytes:
    """What willhaben sends to the inquiry address after an inquiry (HTML only)."""
    mail = EmailMessage()
    mail["From"] = "no-reply@willhaben.at"
    mail["To"] = INQUIRY_ADDRESS
    mail["Subject"] = f"Anfrage zu {title} (no-reply@willhaben.at)"
    mail["Date"] = format_datetime(date)
    mail["Message-ID"] = message_id
    mail.set_content(
        f"""<html><head><style>p {{ color: #333; }}</style></head><body>
<table><tr><td>Anfrage zu {title} willhaben-Code: {code}</td></tr>
<tr><td><p>Lieber willhaben-User,</p><p>Sie haben eine Anfrage auf Ihre Anzeige erhalten.</p>
<p>Adresse: 2511 Beispielsdorf<br>Preis: &euro; 554.000<br>Willhaben-Code: {code}</p>
<p>Gr&ouml;&szlig;tes Anzeigenportal &Ouml;sterreichs</p></td></tr></table>
</body></html>""",
        subtype="html",
    )
    return bytes(mail)


def makler_reply(
    subject='Anfrage zum Objekt "Haus mit Garten in Beispielsdorf"',
    sender="Maria Muster | Muster Immobilien <muster@immo.example>",
    message_id="<2002.77@immo.example>",
    date=dt.datetime(2026, 11, 26, 7, 57, tzinfo=dt.UTC),
    attachments=(("Expose Beispielgasse.pdf", b"%PDF-1.4 invented"),),
    extra="",
    in_reply_to="<never-seen@relay.example>",
    inline_images=(),
) -> bytes:
    """A makler's answer with the exposé attached."""
    mail = EmailMessage()
    mail["From"] = sender
    mail["To"] = INQUIRY_ADDRESS
    mail["Subject"] = subject
    mail["Date"] = format_datetime(date)
    mail["Message-ID"] = message_id
    mail["In-Reply-To"] = in_reply_to
    mail.set_content(
        "<p>Sehr geehrte Damen und Herren,</p>"
        "<p>vielen Dank f&uuml;r Ihr Interesse. Anbei erhalten Sie das Expos&eacute;.</p>"
        f"<p>{extra}</p>"
        "<p>Mit freundlichen Gr&uuml;&szlig;en<br>Maria Muster</p>",
        subtype="html",
    )
    for name, data in inline_images:  # pictures in the body (logo, signature)
        mail.add_related(
            data,
            maintype="image",
            subtype="png",
            cid=f"<{name}>",
            filename=name,
            disposition="inline",
        )
    for name, data, *kind in attachments:
        maintype, subtype = (kind[0] if kind else "application/pdf").split("/")
        mail.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
        if name.startswith("utf-8''"):  # as some mailers send it: not quite RFC 2231
            part = mail.get_payload()[-1]
            del part["Content-Disposition"]
            part["Content-Disposition"] = f'attachment; filename="{name}"'
    return bytes(mail)


class FakeMailbox:
    """Stands in for the IMAP folder: UID → raw mail, plus the folder's UIDVALIDITY."""

    def __init__(self, uidvalidity=1):
        self.uidvalidity = uidvalidity
        self.messages: dict[int, bytes] = {}
        self.fetched: list[int] = []
        self.error: Exception | None = None

    def add(self, raw: bytes) -> int:
        uid = max(self.messages, default=0) + 1
        self.messages[uid] = raw
        return uid

    def __enter__(self):
        if self.error:
            raise self.error
        return self

    def __exit__(self, *exc):
        return False

    def uids_after(self, uid: int) -> list[int]:
        return sorted(u for u in self.messages if u > uid)

    def fetch(self, uid: int) -> bytes:
        self.fetched.append(uid)
        return self.messages[uid]
