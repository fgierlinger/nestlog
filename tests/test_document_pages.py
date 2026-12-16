"""Which pages of a PDF the analysis reads: the first 15 by default, or a from–to range
set on the edit page, e.g. to skip a Gutachten's introduction."""

import io

import pytest
from pypdf import PdfReader, PdfWriter

from nestlog.core import documents
from nestlog.core.analysis import analyse_house
from nestlog.core.models import Document, House

pytestmark = pytest.mark.django_db


def numbered_pdf(pages: int, title: str) -> bytes:
    """Page n is 100 + n points wide, so a test can tell which pages were sent."""
    writer = PdfWriter()
    writer.add_metadata({"/Title": title})
    for n in range(1, pages + 1):
        writer.add_blank_page(width=100 + n, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def sent_pages(data: bytes) -> list[int]:
    return [int(page.mediabox.width) - 100 for page in PdfReader(io.BytesIO(data)).pages]


@pytest.fixture
def leni():
    return House.objects.create(title="Einfamilienhaus Leni", status=House.Status.WATCHING)


def gutachten(house, pages=60, name="Gutachten.pdf", **pages_range):
    doc = documents.add(
        numbered_pdf(pages, name),
        name,
        "application/pdf",
        house=house,
        kind=Document.Kind.VALUATION_REPORT,
    )
    Document.objects.filter(pk=doc.pk).update(**pages_range)
    return Document.objects.get(pk=doc.pk)


def test_without_a_range_the_first_15_pages_are_read(leni, analyst):
    gutachten(leni)

    analyse_house(leni)

    assert sent_pages(analyst.inputs[0].documents[0][1]) == list(range(1, 16))


def test_a_range_reads_just_those_pages(leni, analyst):
    gutachten(leni, pages_from=20, pages_to=30)

    analyse_house(leni)

    assert sent_pages(analyst.inputs[0].documents[0][1]) == list(range(20, 31))
    assert "Gutachten.pdf · pages 20–30 of 60" in analyst.inputs[0].text


def test_a_range_may_be_longer_than_15_pages(leni, analyst):
    gutachten(leni, pages_from=5, pages_to=34)

    analyse_house(leni)

    assert sent_pages(analyst.inputs[0].documents[0][1]) == list(range(5, 35))


def test_from_alone_reads_on_to_the_end_and_to_alone_from_the_start(leni):
    end = gutachten(leni, pages=30, pages_from=21)
    start = gutachten(leni, pages=30, name="Anhang.pdf", pages_to=8)

    plan = {r.document.pk: (r.first, r.read) for r in documents.reading_plan(leni)}

    assert plan[end.pk] == (21, 10)
    assert plan[start.pk] == (1, 8)


def test_a_range_past_the_last_page_stops_there(leni):
    gutachten(leni, pages=40, pages_from=30, pages_to=99)

    (reading,) = documents.reading_plan(leni)

    assert (reading.first, reading.read, reading.note) == (30, 11, "reads pages 30–40 of 40")


def test_a_range_still_counts_towards_40_pages_in_all(leni):
    gutachten(leni, pages_from=1, pages_to=35)
    gutachten(leni, name="Zweites Gutachten.pdf", pages_from=11, pages_to=30)

    second = documents.reading_plan(leni)[1]

    assert (second.first, second.read, second.note) == (11, 5, "reads pages 11–15 of 60")


# The edit page


def test_the_edit_page_sets_and_clears_the_range(alex, leni):
    doc = gutachten(leni)
    edit = alex.get(f"/houses/{leni.pk}/edit/").text
    assert f'name="pages-from-{doc.pk}"' in edit and f'name="pages-to-{doc.pk}"' in edit
    assert 'placeholder="1"' in edit and 'placeholder="15"' in edit

    form = {"title": leni.title, f"pages-from-{doc.pk}": "20", f"pages-to-{doc.pk}": "45"}
    alex.post(f"/houses/{leni.pk}/edit/", form)
    doc.refresh_from_db()
    assert (doc.pages_from, doc.pages_to) == (20, 45)

    form = {"title": leni.title, f"pages-from-{doc.pk}": "", f"pages-to-{doc.pk}": "x"}
    alex.post(f"/houses/{leni.pk}/edit/", form)
    doc.refresh_from_db()
    assert (doc.pages_from, doc.pages_to) == (None, None)


def test_a_backwards_range_is_turned_around(alex, leni):
    doc = gutachten(leni)

    form = {"title": leni.title, f"pages-from-{doc.pk}": "40", f"pages-to-{doc.pk}": "25"}
    alex.post(f"/houses/{leni.pk}/edit/", form)

    doc.refresh_from_db()
    assert (doc.pages_from, doc.pages_to) == (25, 40)


def test_images_have_no_range(alex, leni):
    image = documents.add(b"\xff\xd8\xff jpeg", "Grundriss.jpg", "image/jpeg", house=leni)

    assert f'name="pages-from-{image.pk}"' not in alex.get(f"/houses/{leni.pk}/edit/").text


def test_the_documents_panel_says_which_pages_are_read(alex, leni):
    gutachten(leni, pages_from=20, pages_to=30)

    assert "reads pages 20–30 of 60" in alex.get(f"/houses/{leni.pk}/").text
