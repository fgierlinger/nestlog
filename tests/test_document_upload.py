"""Uploading documents to a house: several at once, chosen or dropped on the panel."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from nestlog.core.models import Analysis, Document, House

pytestmark = pytest.mark.django_db

PDF = b"%PDF-1.4 an invented document"


@pytest.fixture
def leni():
    return House.objects.create(title="Einfamilienhaus Leni", status=House.Status.INQUIRED)


def pdf(name, extra=b""):
    return SimpleUploadedFile(name, PDF + name.encode() + extra, content_type="application/pdf")


def upload(client, house, *files):
    return client.post(f"/houses/{house.pk}/documents/", {"file": list(files)}, follow=True)


def test_several_documents_at_once(alex, leni):
    page = upload(alex, leni, pdf("Exposé.pdf"), pdf("Grundriss EG.pdf"), pdf("Lageplan.pdf"))

    assert sorted(Document.objects.values_list("name", flat=True)) == [
        "Exposé.pdf",
        "Grundriss EG.pdf",
        "Lageplan.pdf",
    ]
    assert "Added 3 documents." in page.text
    assert leni.analyses.count() == 1  # one analysis for the lot
    assert leni.analyses.get().trigger == Analysis.Trigger.AUTO


def test_one_document_still_works(alex, leni):
    page = upload(alex, leni, pdf("Exposé.pdf"))

    assert Document.objects.get().name == "Exposé.pdf"
    assert "Added Exposé.pdf." in page.text


def test_files_that_are_no_pdf_or_image_are_skipped_and_named(alex, leni):
    notes = SimpleUploadedFile("Notizen.docx", b"PK word", content_type="application/msword")

    page = upload(alex, leni, pdf("Exposé.pdf"), notes)

    assert list(Document.objects.values_list("name", flat=True)) == ["Exposé.pdf"]
    assert "Not added: Notizen.docx (only PDFs and images)." in page.text


def test_files_over_the_limit_are_skipped(alex, leni, monkeypatch):
    monkeypatch.setattr("nestlog.core.views.UPLOAD_LIMIT", 40)

    page = upload(alex, leni, pdf("Kurz.pdf"), pdf("Lang.pdf", b"x" * 100))

    assert list(Document.objects.values_list("name", flat=True)) == ["Kurz.pdf"]
    assert "Lang.pdf (larger than 50 MB)" in page.text


def test_no_starred_document_starts_no_analysis(alex, leni):
    upload(alex, leni, pdf("Nutzwertgutachten.pdf"), pdf("Lageplan.pdf"))

    assert not leni.analyses.exists()


def test_the_panel_takes_several_files_and_drops(alex, leni):
    page = alex.get(f"/houses/{leni.pk}/").text

    assert 'name="file" accept="application/pdf,image/*" multiple' in page
    assert "data-drop-upload" in page
    assert "Drop PDFs or images here" in page
    assert "nestlog/upload.js" in page
