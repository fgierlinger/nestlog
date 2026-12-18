"""Slice 5c: attachments become documents on the house; documents can be added by hand."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from nestlog.core.documents import kind_from_name
from nestlog.core.models import Document, House, Mail, MailboxState
from nestlog.core.scheduler import tick
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")
NOW = dt.datetime(2026, 11, 27, 9, 0, tzinfo=VIENNA)
PDF = b"%PDF-1.4 an invented expose"
PNG = b"\x89PNG\r\n\x1a\n an invented picture"


@pytest.fixture
def mailbox(settings, monkeypatch):
    settings.IMAP_HOST = "bridge"
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    box = FakeMailbox()
    monkeypatch.setattr("nestlog.core.mail.get_mailbox", lambda: box)
    return box


@pytest.fixture
def check(mailbox):
    clock = [NOW]

    def run(*raws):
        for raw in raws:
            mailbox.add(raw)
        tick(clock[0])
        clock[0] += dt.timedelta(minutes=5)

    return run


@pytest.fixture
def leni():
    return House.objects.create(title="Einfamilienhaus Leni", status=House.Status.INQUIRED)


def reply(**kwargs):
    return makler_reply(subject="Exposé - Einfamilienhaus Leni", **kwargs)


def panel(client, house):
    page = client.get(f"/houses/{house.pk}/").text
    start = page.index('id="documents"')
    return page[start : page.index("</section>", start)]


# S1: what is kept


def test_attachments_become_documents_and_body_images_are_ignored(check, leni, data_dir):
    check(
        reply(
            attachments=[
                ("Expose Brunnengasse.pdf", PDF),
                ("Bildschirmfoto Lageplan.png", PNG, "image/png"),
            ],
            inline_images=[("logo.png", b"\x89PNG small logo"), ("banner.png", PNG * 4000)],
        )
    )

    documents = Document.objects.order_by("name")
    assert [d.name for d in documents] == ["Bildschirmfoto Lageplan.png", "Expose Brunnengasse.pdf"]
    expose = documents.get(name="Expose Brunnengasse.pdf")
    assert (data_dir / expose.file.name).read_bytes() == PDF
    assert expose.size == len(PDF)
    assert expose.mail == Mail.objects.get()


def test_file_names_in_the_odd_utf8_form_are_cleaned(check, leni):
    check(reply(attachments=[("utf-8''04 Plane Pulverturmstra%C3%9Fe.pdf", PDF)]))

    assert Document.objects.get().name == "04 Plane Pulverturmstraße.pdf"


# S2: the kind from the name


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Expose Brunnengasse.pdf", "expose"),
        ("Exposé.pdf", "expose"),
        ("EXPOSE_Haus.PDF", "expose"),
        ("04 Plane Pulverturmstrasse.pdf", "floor_plan"),
        ("Grundriss_EG_OG.pdf", "floor_plan"),
        ("Pläne Keller.pdf", "floor_plan"),
        ("05 Energieausweis.pdf", "energy_certificate"),
        ("Energieausweis_2019.pdf", "energy_certificate"),
        ("02 Nutzwertgutachten.PDF", "other"),
        ("RE Nebenkosten Kauf_Verkauf_.pdf", "other"),
        ("Planung Garten.pdf", "other"),
        ("Bildschirmfoto 2026-02-15.png", "other"),
    ],
)
def test_the_kind_comes_from_the_file_name(name, kind):
    assert kind_from_name(name) == kind


# S3: the Documents panel


def test_the_house_lists_its_documents_with_kind_size_and_mail(alex, check, leni):
    check(reply(attachments=[("Expose Brunnengasse.pdf", PDF * 1000)]))

    documents = panel(alex, leni)

    assert "Exposé" in documents
    assert "Expose Brunnengasse.pdf" in documents
    assert "26 KB" in documents  # 27,000 bytes
    assert "Mail of 26.11.2026" in documents


def test_a_document_opens_in_the_browser(alex, check, leni):
    check(reply(attachments=[("Expose Brunnengasse.pdf", PDF)]))
    document = Document.objects.get()

    response = alex.get(f"/documents/{document.pk}/")

    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"].startswith("inline")
    assert b"".join(response.streaming_content) == PDF
    assert Client().get(f"/documents/{document.pk}/").status_code == 302  # login first


def test_documents_go_with_their_mail(alex, check, leni):
    check(reply(attachments=[("Expose Brunnengasse.pdf", PDF)]))

    alex.post(f"/mails/{Mail.objects.get().pk}/unassign/")

    assert "Expose Brunnengasse.pdf" not in panel(alex, leni)
    assert "Expose Brunnengasse.pdf" in alex.get("/inbox/").text  # listed with its mail


# S4: the same file twice


def test_the_same_file_twice_is_listed_once(alex, check, leni):
    check(reply(attachments=[("Expose.pdf", PDF)]))
    check(reply(attachments=[("Expose neu.pdf", PDF)], message_id="<again@immo.example>"))

    documents = panel(alex, leni)

    assert documents.count("<li") == 1


# S6: mails stored before documents existed


def test_mails_stored_before_get_their_documents_at_the_next_check(check, leni):
    check(reply(attachments=[("Expose.pdf", PDF)]))
    Document.objects.all().delete()
    Mail.objects.update(documents_extracted=False)
    MailboxState.objects.update(last_attempt=None)

    check()

    assert Document.objects.get().name == "Expose.pdf"


# S7: by hand


def test_a_document_can_be_added_by_hand(alex, leni):
    upload = SimpleUploadedFile("Grundriss Keller.pdf", PDF, content_type="application/pdf")

    response = alex.post(f"/houses/{leni.pk}/documents/", {"file": upload})

    assert response.status_code == 302
    document = Document.objects.get()
    assert document.house == leni and document.kind == "floor_plan"
    assert "Added by alex" in panel(alex, leni)


def test_only_pdfs_and_images_can_be_added(alex, leni):
    upload = SimpleUploadedFile("tool.exe", b"MZ", content_type="application/octet-stream")

    alex.post(f"/houses/{leni.pk}/documents/", {"file": upload})

    assert not Document.objects.exists()
    assert "Not added: tool.exe (only PDFs and images)." in alex.get(f"/houses/{leni.pk}/").text


def test_the_kind_is_a_label_that_marks_what_the_analysis_reads(alex, check, leni):
    check(reply(attachments=[("Expose.pdf", PDF), ("Nutzwertgutachten.pdf", PDF + b"2")]))

    documents = panel(alex, leni)

    assert "<select" not in documents
    expose = documents[documents.index("Expose.pdf") :]
    assert 'class="pill read" title="Read by the analysis">✦ Exposé<' in expose
    other = documents[documents.index("Nutzwertgutachten.pdf") :]
    assert 'class="pill plain" title="Not read by the analysis">Other<' in other
    assert "✦ read by the analysis" in documents


def test_the_kind_is_changed_on_the_edit_page(alex, check, leni):
    check(reply(attachments=[("Unterlagen.pdf", PDF)]))
    document = Document.objects.get()
    assert document.kind == "other"
    edit = alex.get(f"/houses/{leni.pk}/edit/").text
    assert f'name="kind-{document.pk}"' in edit

    alex.post(f"/houses/{leni.pk}/edit/", {"title": leni.title, f"kind-{document.pk}": "expose"})

    document.refresh_from_db()
    assert document.kind == "expose"


def test_an_upload_takes_its_kind_from_the_name(alex, leni):
    upload = SimpleUploadedFile("Energieausweis 2019.pdf", PDF, content_type="application/pdf")

    alex.post(f"/houses/{leni.pk}/documents/", {"file": upload})

    assert Document.objects.get().kind == "energy_certificate"
