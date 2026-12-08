"""Slice 5c: documents of a house: a mail's attachments, and files added by hand."""

import hashlib
import logging
import re
import unicodedata
from email import policy
from email.parser import BytesParser
from urllib.parse import unquote

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q

from nestlog.core.models import Document, Mail

log = logging.getLogger(__name__)
Kind = Document.Kind
FLOOR_PLAN_WORDS = {"plan", "plane", "plaene", "grundriss", "grundrisse"}
# "utf-8''04 Plane.pdf": an RFC 2231 encoding that arrives as a plain file name.
ODD_UTF8 = re.compile(r"^[\w-]+'[\w-]*'")


def kind_from_name(name: str) -> str:
    words = re.findall(r"[a-z]+", _plain(name))
    if any(w.startswith("expos") for w in words):
        return Kind.EXPOSE
    if any(w.startswith("energieausweis") for w in words):
        return Kind.ENERGY_CERTIFICATE
    if any(w in FLOOR_PLAN_WORDS or w.startswith("grundriss") for w in words):
        return Kind.FLOOR_PLAN
    return Kind.OTHER


def _plain(name: str) -> str:
    """Lower case without accents; ä → ae as Austrians write it without umlauts."""
    name = name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()


def clean_name(name: str) -> str:
    if ODD_UTF8.match(name):
        name = unquote(ODD_UTF8.sub("", name), encoding="utf-8", errors="replace")
    return name.replace("/", "_").replace("\\", "_").strip()[:255] or "attachment"


def extract_pending() -> int:
    """Attachments of every mail not looked at yet (new mails, and mails from before 5c)."""
    count = 0
    for mail in Mail.objects.filter(documents_extracted=False).order_by("id"):
        try:
            count += extract(mail)
        except Exception:  # one broken mail must not stop the others
            log.exception("Attachments of mail %s could not be read", mail.pk)
    return count


def extract(mail: Mail) -> int:
    """Keep the parts sent as attachments; pictures in the body (inline) are ignored."""
    with mail.file.open("rb") as raw:
        message = BytesParser(policy=policy.default).parse(raw)
    kept = 0
    with transaction.atomic():
        for part in message.walk():
            if part.is_multipart() or part.get_content_disposition() != "attachment":
                continue
            data = part.get_payload(decode=True) or b""
            if not data:
                continue
            name = clean_name(part.get_filename() or "attachment")
            add(data, name, part.get_content_type(), mail=mail)
            kept += 1
        mail.documents_extracted = True
        mail.save(update_fields=["documents_extracted"])
    return kept


def add(data: bytes, name: str, content_type: str, *, mail=None, house=None, user=None, kind=None):
    document = Document(
        mail=mail,
        house=house,
        name=name,
        size=len(data),
        content_type=content_type,
        sha256=hashlib.sha256(data).hexdigest(),
        kind=kind or kind_from_name(name),
        uploaded_by=user,
    )
    document.file.save(name, ContentFile(data), save=False)
    document.save()
    return document


def for_house(house) -> list[Document]:
    """The house's documents, oldest first; the same file sent twice is listed once."""
    seen, result = set(), []
    query = Q(house=house) | Q(mail__house=house)
    for document in Document.objects.filter(query).select_related("mail", "uploaded_by"):
        if document.sha256 not in seen:
            seen.add(document.sha256)
            result.append(document)
    return result
