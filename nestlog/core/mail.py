"""Reading the inquiry folder: every new mail is stored once, as .eml plus a Mail record."""

import datetime as dt
import hashlib
import imaplib
import logging
import re
import ssl
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from nestlog.core.documents import extract_pending
from nestlog.core.mail_text import mail_links, mail_text
from nestlog.core.matching import match_waiting
from nestlog.core.models import Mail, MailboxState

log = logging.getLogger(__name__)

CHECK_EVERY = dt.timedelta(minutes=5)


class CertificateMismatch(Exception):
    pass


class FolderNotFound(Exception):
    pass


class StartTlsMissing(Exception):
    def __str__(self):
        return (
            "The mail server does not offer STARTTLS; "
            "check NESTLOG_IMAP_TLS (ssl or starttls) and the port."
        )


def check_mail_if_due(now: dt.datetime) -> None:
    """Called by the scheduler every minute; reads the folder every five minutes."""
    if not settings.IMAP_HOST:
        return
    state = MailboxState.load()
    if state.last_attempt and now - state.last_attempt < CHECK_EVERY:
        return
    state.last_attempt = now
    state.save(update_fields=["last_attempt"])
    try:
        new = fetch_mails(get_mailbox())
    except Exception as error:  # every failure is shown on the Admin page
        log.warning("Mail check failed: %r", error)
        MailboxState.objects.filter(pk=state.pk).update(error=describe(error))
        return
    MailboxState.objects.filter(pk=state.pk).update(last_check=now, error="")
    extract_pending()
    read_pending_links()
    placed = match_waiting(now)
    if new or placed:
        log.info("Stored %d new mails, matched %d to houses", new, placed)


def describe(error: Exception) -> str:
    if isinstance(error, (CertificateMismatch, FolderNotFound, StartTlsMissing)):
        return str(error)
    if isinstance(error, imaplib.IMAP4.error):
        return f"Sign-in failed: {_text(error)}"
    if isinstance(error, ssl.SSLError):
        return f"Secure connection failed: {error}"
    if isinstance(error, OSError):
        return f"Cannot reach the mail server: {error.strerror or error}"
    return f"Mail check failed: {error!r}"


def _text(error) -> str:
    value = error.args[0] if error.args else error
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


def tls_context() -> ssl.SSLContext:
    """Normal verification, unless the certificate is pinned or checking is switched off."""
    context = ssl.create_default_context()
    if settings.IMAP_TLS_FINGERPRINT or not settings.IMAP_TLS_VERIFY:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def check_certificate(der: bytes, fingerprint: str) -> None:
    """Raise unless the server's certificate has the pinned SHA-256 fingerprint."""
    seen = hashlib.sha256(der).hexdigest()
    wanted = re.sub(r"[^0-9a-f]", "", fingerprint.lower().removeprefix("sha256:"))
    if seen != wanted:
        pretty = ":".join(seen[i : i + 2] for i in range(0, len(seen), 2)).upper()
        raise CertificateMismatch(
            f"The mail server's certificate has the fingerprint sha256:{pretty}, "
            "not the one in NESTLOG_IMAP_TLS_FINGERPRINT."
        )


def get_mailbox():
    return ImapMailbox()


class ImapMailbox:
    """The configured folder, opened read-only: mails are never marked, moved or deleted."""

    def __enter__(self):
        port = settings.IMAP_PORT or (993 if settings.IMAP_TLS == "ssl" else 143)
        context = tls_context()
        if settings.IMAP_TLS == "ssl":
            self.imap = imaplib.IMAP4_SSL(settings.IMAP_HOST, port, ssl_context=context, timeout=30)
        else:
            self.imap = imaplib.IMAP4(settings.IMAP_HOST, port, timeout=30)
            if "STARTTLS" not in self.imap.capabilities:
                self.imap.shutdown()
                raise StartTlsMissing()
            self.imap.starttls(ssl_context=context)
        try:
            if settings.IMAP_TLS_FINGERPRINT:
                check_certificate(
                    self.imap.sock.getpeercert(binary_form=True), settings.IMAP_TLS_FINGERPRINT
                )
            self.imap.login(settings.IMAP_USER, settings.IMAP_PASSWORD)
            status, _ = self.imap.select(_quoted(settings.IMAP_FOLDER), readonly=True)
            if status != "OK":
                raise FolderNotFound(f"Folder {settings.IMAP_FOLDER!r} not found on the server")
            self.uidvalidity = int(self.imap.untagged_responses["UIDVALIDITY"][0])
        except BaseException:
            self.imap.shutdown()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.imap.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
        return False

    def uids_after(self, uid: int) -> list[int]:
        _, data = self.imap.uid("SEARCH", None, f"UID {uid + 1}:*")
        # "n:*" always includes the newest mail, even when its UID is below n.
        return sorted(u for u in map(int, (data[0] or b"").split()) if u > uid)

    def fetch(self, uid: int) -> bytes:
        status, data = self.imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
        parts = [item[1] for item in data if isinstance(item, tuple)]
        if status != "OK" or not parts:
            raise imaplib.IMAP4.error(f"Could not fetch mail UID {uid}")
        return parts[0]


def _quoted(folder: str) -> str:
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fetch_mails(mailbox) -> int:
    """Store the folder's new mails. Returns how many were new."""
    state = MailboxState.load()
    new = 0
    with mailbox as folder:
        if folder.uidvalidity != state.uidvalidity:
            # The folder was rebuilt: UIDs start over. Message-IDs keep mails unique.
            state.uidvalidity, state.last_uid = folder.uidvalidity, 0
        for uid in folder.uids_after(state.last_uid):
            new += store(folder.fetch(uid))
            state.last_uid = uid
            state.save(update_fields=["uidvalidity", "last_uid"])
    state.save()
    return new


def store(raw: bytes) -> bool:
    """Keep one raw mail unless it is known already. True when it was new."""
    message = BytesParser(policy=policy.default).parsebytes(raw)
    message_id = (message["Message-ID"] or "").strip()
    if not message_id:
        message_id = f"<sha256-{hashlib.sha256(raw).hexdigest()}@nestlog>"
    if Mail.objects.filter(message_id=message_id).exists():
        return False
    sender = str(message["From"] or "")
    mail = Mail(
        message_id=message_id,
        direction=Mail.Direction.OUT if _ours(sender) else Mail.Direction.IN,
        sender=sender,
        to=str(message["To"] or ""),
        subject=str(message["Subject"] or "")[:500],
        date=_date(message),
        text=mail_text(message),
        links=mail_links(message),
    )
    with transaction.atomic():
        mail.file.save(
            f"{hashlib.sha256(message_id.encode()).hexdigest()[:16]}.eml",
            ContentFile(raw),
            save=False,
        )
        mail.save()
    return True


def read_pending_links() -> None:
    """The links of mails stored before nestlog kept them."""
    for mail in Mail.objects.filter(links__isnull=True).order_by("id"):
        try:
            with mail.file.open("rb") as raw:
                mail.links = mail_links(BytesParser(policy=policy.default).parse(raw))
        except Exception:  # one broken mail must not stop the others
            log.exception("Links of mail %s could not be read", mail.pk)
            mail.links = []
        mail.save(update_fields=["links"])


def _ours(sender: str) -> bool:
    ours = {address.lower() for address in settings.INQUIRY_ADDRESSES}
    return any(address.lower() in ours for _, address in getaddresses([sender]))


def _date(message):
    try:
        date = parsedate_to_datetime(str(message["Date"]))
    except (TypeError, ValueError):
        return timezone.now()
    return date if timezone.is_aware(date) else timezone.make_aware(date)
