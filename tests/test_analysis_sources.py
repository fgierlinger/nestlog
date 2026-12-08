"""Slice 5d-1: the analysis also reads the house's mails and its ✦ documents, within limits."""

import datetime as dt
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from pypdf import PdfReader, PdfWriter

from nestlog.core import documents
from nestlog.core.analysis import analyse_house
from nestlog.core.mail import store
from nestlog.core.matching import assign
from nestlog.core.models import Analysis, Document, House, Mail
from tests.mail_samples import INQUIRY_ADDRESS, makler_reply, willhaben_copy

pytestmark = pytest.mark.django_db


def pdf(pages: int, title: str = "") -> bytes:
    writer = PdfWriter()
    writer.add_metadata({"/Title": title})  # so two test files are never the same file
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def pages_of(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


@pytest.fixture
def leni(settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    return House.objects.create(title="Einfamilienhaus Leni", status=House.Status.INQUIRED)


def receive(house, raw):
    """A mail that arrived and was assigned to the house."""
    store(raw)
    mail = Mail.objects.order_by("-id").first()
    documents.extract(mail)
    Mail.objects.filter(pk=mail.pk).update(house=house)
    return mail


def document(house, name, pages, kind=None):
    return documents.add(pdf(pages, name), name, "application/pdf", house=house, kind=kind)


# S1: what goes in


def test_the_houses_mails_go_in_but_not_willhabens_copy(leni, analyst):
    receive(leni, willhaben_copy())
    receive(leni, makler_reply(attachments=(), extra="Die Heizung wurde 2015 erneuert."))
    receive(
        leni,
        makler_reply(
            sender=f"Alex <{INQUIRY_ADDRESS}>",
            message_id="<ours@x>",
            subject="Frage",
            attachments=(),
            extra="Ist der Keller trocken?",
        ),
    )

    analyse_house(leni)

    text = analyst.inputs[0].text
    assert "## Mails" in text
    assert "Die Heizung wurde 2015 erneuert." in text
    assert "Ist der Keller trocken?" in text
    assert "(sent by us)" in text
    assert "Willhaben-Code" not in text


def test_quoted_earlier_messages_are_cut_off(leni, analyst):
    receive(
        leni,
        makler_reply(
            attachments=(),
            extra="Gerne am Samstag.</p><p>Am 01.12.2026 schrieb Alex:<br>&gt; Wann geht es?",
        ),
    )

    analyse_house(leni)

    text = analyst.inputs[0].text
    assert "Gerne am Samstag." in text
    assert "Wann geht es?" not in text
    assert "schrieb Alex" not in text


def test_only_the_20_newest_mails_go_in(leni, analyst):
    start = timezone.now() - dt.timedelta(days=30)
    for n in range(25):
        receive(
            leni,
            makler_reply(
                subject=f"Mail Nummer {n:02}",
                message_id=f"<n{n}@x>",
                attachments=(),
                date=start + dt.timedelta(days=n),
            ),
        )

    analyse_house(leni)

    text = analyst.inputs[0].text
    assert "Mail Nummer 04" not in text
    assert "Mail Nummer 05" in text and "Mail Nummer 24" in text


def test_only_starred_documents_go_in_as_pdfs(leni, analyst):
    document(leni, "Exposé.pdf", 3)
    document(leni, "Nutzwertgutachten.pdf", 4)

    analyse_house(leni)

    sent = analyst.inputs[0].documents
    assert [name for name, _ in sent] == ["Exposé.pdf"]
    assert pages_of(sent[0][1]) == 3


def test_a_long_document_is_cut_to_15_pages(leni, analyst):
    document(leni, "05 Energieausweis.pdf", 25)

    analyse_house(leni)

    assert pages_of(analyst.inputs[0].documents[0][1]) == 15


def test_at_most_40_pages_in_all_exposes_first(leni, analyst):
    document(leni, "05 Energieausweis.pdf", 15)
    document(leni, "Grundriss.pdf", 15)
    document(leni, "Exposé.pdf", 15)

    analyse_house(leni)

    sent = {name: pages_of(data) for name, data in analyst.inputs[0].documents}
    assert sent == {"Exposé.pdf": 15, "Grundriss.pdf": 15, "05 Energieausweis.pdf": 10}


def test_an_unreadable_pdf_is_skipped_and_named(leni, analyst):
    documents.add(b"%PDF-1.4 broken", "Exposé.pdf", "application/pdf", house=leni)

    analysis = analyse_house(leni)

    assert analyst.inputs[0].documents == []
    assert analysis.inputs["not_read"] == ["Exposé.pdf (cannot be read)"]


# S2: what starts an analysis


def test_a_new_starred_document_starts_an_analysis(leni, client):
    mail = receive(leni, makler_reply(date=timezone.now()))  # with an exposé
    Mail.objects.filter(pk=mail.pk).update(house=None)
    mail.refresh_from_db()

    assign(mail, leni, Mail.Match.TITLE)

    assert leni.analyses.get().trigger == Analysis.Trigger.AUTO


def test_a_mail_without_starred_document_starts_none(leni):
    mail = receive(leni, makler_reply(date=timezone.now(), attachments=()))
    Mail.objects.filter(pk=mail.pk).update(house=None)
    mail.refresh_from_db()

    assign(mail, leni, Mail.Match.TITLE)

    assert not leni.analyses.exists()


def test_an_old_mail_with_a_document_starts_none(leni):
    mail = receive(leni, makler_reply(date=timezone.now() - dt.timedelta(days=30)))
    Mail.objects.filter(pk=mail.pk).update(house=None)
    mail.refresh_from_db()

    assign(mail, leni, Mail.Match.TITLE)

    assert not leni.analyses.exists()


def test_an_uploaded_starred_document_starts_an_analysis(alex, leni):
    upload = SimpleUploadedFile("Grundriss.pdf", pdf(2), content_type="application/pdf")

    alex.post(f"/houses/{leni.pk}/documents/", {"file": upload})

    assert leni.analyses.get().trigger == Analysis.Trigger.AUTO


def test_the_analysis_box_says_what_arrived_since(alex, leni, analyst):
    analyse_house(leni)
    receive(leni, makler_reply(attachments=()))
    document(leni, "Grundriss.pdf", 2)

    page = alex.get(f"/houses/{leni.pk}/").text

    assert "New since this analysis: 1 mail, 1 document." in page


# S5: what was read, and the page notes next to documents


def test_the_analysis_box_lists_what_was_read(alex, leni, analyst):
    receive(leni, makler_reply(attachments=()))
    document(leni, "Exposé.pdf", 3)
    document(leni, "05 Energieausweis.pdf", 25)
    document(leni, "Nutzwertgutachten.pdf", 4)
    analyse_house(leni)

    page = alex.get(f"/houses/{leni.pk}/").text
    box = page[page.index('id="analysis"') :]

    assert "Read: 1 mail, 2 documents" in box
    assert "Exposé.pdf · 3 pages" in box
    assert "05 Energieausweis.pdf · first 15 of 25 pages" in box
    assert "Not read: Nutzwertgutachten.pdf (Other)" in box


def test_documents_show_a_note_only_when_cut_or_skipped(alex, leni):
    document(leni, "Exposé.pdf", 30)  # 15 read
    document(leni, "Grundriss.pdf", 10)  # 10 read: 25
    document(leni, "05 Energieausweis.pdf", 25)  # 15 read: 40
    document(leni, "Energieausweis 2.pdf", 4)  # nothing left

    page = alex.get(f"/houses/{leni.pk}/").text
    panel = page[
        page.index('id="documents"') : page.index("</section>", page.index('id="documents"'))
    ]

    def line(name):
        start = panel.index(name)
        return panel[start : panel.index("</li>", start)]

    assert "reads pages 1–15 of 30" in line("Exposé.pdf")
    assert "reads" not in line("Grundriss.pdf")
    assert "reads pages 1–15 of 25" in line("05 Energieausweis.pdf")
    assert "not read: 40-page limit reached" in line("Energieausweis 2.pdf")
    assert "up to 15 pages each, 40 in all" in panel
    assert Document.objects.get(name="Exposé.pdf").page_count == 30
