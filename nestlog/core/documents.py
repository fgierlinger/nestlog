"""Slice 5c: documents of a house: a mail's attachments, and files added by hand."""

import hashlib
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from urllib.parse import unquote

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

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


# What the analysis reads (cost): ✦ kinds only, each cut to its first pages, all within
# settings.ANALYSIS_MAX_PAGES. A range set on the edit page is read in full, on top of that.
PAGES_PER_DOCUMENT = 15
READING_ORDER = [Kind.EXPOSE, Kind.VALUATION_REPORT, Kind.FLOOR_PLAN, Kind.ENERGY_CERTIFICATE]


@dataclass
class Reading:
    """How much of one ✦ document the analysis reads: `read` pages from page `first`."""

    document: Document
    pages: int | None  # all pages of a PDF; None for an image
    read: int  # pages read; 0 = not read
    note: str = ""  # shown next to the document when it is cut or skipped
    first: int = 1

    @property
    def last(self) -> int:
        return self.first + self.read - 1

    @property
    def summary(self) -> str:
        if self.pages is None:
            return f"{self.document.name} · image"
        if self.read == self.pages:
            return f"{self.document.name} · {self.pages} page{'s' if self.pages != 1 else ''}"
        if self.first == 1:
            return f"{self.document.name} · first {self.read} of {self.pages} pages"
        return f"{self.document.name} · pages {self.first}–{self.last} of {self.pages}"


def reading_plan(house) -> list[Reading]:
    """The ✦ documents in reading order (exposé, Gutachten, floor plans, energy
    certificates)."""
    starred = [d for d in for_house(house) if d.read_by_analysis]
    starred.sort(key=lambda d: (READING_ORDER.index(d.kind), d.added_at, d.pk))
    limit = settings.ANALYSIS_MAX_PAGES
    left, plan = limit, []
    for document in starred:
        if document.is_image:
            plan.append(Reading(document, None, 1))
            continue
        pages = page_count(document)
        if pages is None:
            plan.append(Reading(document, None, 0, "not read: the PDF cannot be opened"))
            continue
        first, last = page_range(document, pages)
        read = last - first + 1
        if not document.has_page_range:
            read = min(read, left)
            left -= read
        reading = Reading(document, pages, read, first=first)
        if read == 0:
            reading.note = f"not read: {limit}-page limit reached"
        elif read < pages:
            reading.note = f"reads pages {first}–{reading.last} of {pages}"
        plan.append(reading)
    return plan


def page_range(document: Document, pages: int) -> tuple[int, int]:
    """The first and last page to read: the range set on the edit page, kept within the
    document; without one, the first PAGES_PER_DOCUMENT."""
    if not document.has_page_range:
        return 1, min(pages, PAGES_PER_DOCUMENT)
    first = min(max(document.pages_from or 1, 1), pages)
    last = min(document.pages_to or pages, pages)
    return first, max(first, last)


def page_count(document: Document) -> int | None:
    """Pages of a PDF, counted once and kept; None when it cannot be opened."""
    if document.unreadable:
        return None
    if document.page_count is None:
        try:
            document.page_count = len(_reader(document).pages)
        except (PyPdfError, OSError, ValueError) as error:
            log.warning("Document %s cannot be read: %s", document.pk, error)
            document.unreadable = True
            document.save(update_fields=["unreadable"])
            return None
        document.save(update_fields=["page_count"])
    return document.page_count


def pages(document: Document, first: int, count: int) -> bytes:
    """`count` pages from page `first` (1-based) as a PDF of their own."""
    with document.file.open("rb") as source:
        data = source.read()
    if first == 1 and count >= (document.page_count or 0):
        return data
    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    for page in reader.pages[first - 1 : first - 1 + count]:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _reader(document: Document) -> PdfReader:
    with document.file.open("rb") as source:
        reader = PdfReader(io.BytesIO(source.read()))
    if reader.is_encrypted:
        raise ValueError("password protected")
    return reader
