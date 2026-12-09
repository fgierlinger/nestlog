"""Quick entry: a call, viewing or note with photos, saved to the house's timeline."""

import datetime as dt
import io
import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from PIL import Image

from nestlog.core.analysis import analyse_house
from nestlog.core.models import Entry, House

pytestmark = pytest.mark.django_db


def photo(name="keller.jpg", size=(4000, 3000), color="gray"):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/jpeg")


def local(text):
    return timezone.make_aware(dt.datetime.fromisoformat(text))


@pytest.fixture
def leni():
    return House.objects.create(
        title="Einfamilienhaus Leni", status=House.Status.DOCUMENTS_RECEIVED
    )


def log(client, house, kind="note", text="Schule 900 m entfernt.", when=None, **extra):
    when = when or timezone.localtime().strftime("%Y-%m-%dT%H:%M")
    data = {"house": house.pk, "kind": kind, "at": when, "text": text, **extra}
    return client.post("/entries/new/", data)


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def notes(client, house):
    page = client.get(f"/houses/{house.pk}/?timeline=notes").text
    start = page.index('id="timeline"')
    return page[start : page.index("</section>", start)]


# S1: into the timeline


def test_a_call_goes_into_the_timeline(alex, leni):
    response = log(
        alex,
        leni,
        "call",
        "Verkäufer zieht nach Graz.",
        "2026-12-03T17:15",
        with_whom="Petra Huber",
    )

    assert response.status_code == 302 and response["Location"] == f"/houses/{leni.pk}/#timeline"
    entries = text(notes(alex, leni))
    assert "Call with Petra Huber" in entries
    assert "03.12.2026, 17:15" in entries
    assert "alex" in entries
    assert "Verkäufer zieht nach Graz." in entries


def test_the_form_starts_from_the_house_or_from_the_list(alex, leni):
    from_house = alex.get(f"/entries/new/?house={leni.pk}").text
    assert f'<option value="{leni.pk}" selected>' in from_house

    houses = alex.get("/").text
    assert 'fab" href="/entries/new/"' in houses and 'href="/entries/new/"' in houses
    assert f'href="/entries/new/?house={leni.pk}"' in alex.get(f"/houses/{leni.pk}/").text


def test_the_text_is_required(alex, leni):
    response = log(alex, leni, text="")

    assert response.status_code == 200
    assert not Entry.objects.exists()


# S2: photos


def test_photos_are_scaled_down_and_shown_as_thumbnails(alex, leni, data_dir):
    log(alex, leni, "viewing", "Keller trocken.", photos=[photo(), photo("dach.jpg")])

    entry = Entry.objects.get()
    shots = list(entry.photos.all())
    assert len(shots) == 2
    assert max(Image.open(data_dir / shots[0].file.name).size) == 2048
    assert max(Image.open(data_dir / shots[0].thumb.name).size) == 480
    html = notes(alex, leni)
    assert html.count(f'href="/entries/photos/{shots[0].pk}/"') == 1
    assert f'src="/entries/photos/{shots[0].pk}/?thumb=1"' in html


def test_at_most_30_photos(alex, leni):
    response = log(
        alex,
        leni,
        "viewing",
        "Viele Fotos.",
        photos=[photo(f"{n}.jpg", (40, 30)) for n in range(31)],
    )

    assert not Entry.objects.exists()
    assert "At most 30 photos" in response.text


def test_photos_need_login(alex, leni):
    log(alex, leni, "viewing", "Keller.", photos=[photo(size=(40, 30))])
    shot = Entry.objects.get().photos.get()

    assert alex.get(f"/entries/photos/{shot.pk}/").status_code == 200
    assert Client().get(f"/entries/photos/{shot.pk}/").status_code == 302


# S3: both can edit and delete


def test_the_other_person_can_edit_and_delete(alex, sam, leni):
    log(alex, leni, text="Erster Eindruck gut.")
    entry = Entry.objects.get()

    sam.post(
        f"/entries/{entry.pk}/edit/",
        {
            "house": leni.pk,
            "kind": "note",
            "at": "2026-12-04T18:10",
            "text": "Eindruck gut, Straße laut.",
        },
    )
    entry.refresh_from_db()
    assert entry.text == "Eindruck gut, Straße laut."
    assert "edited by sam" in text(notes(alex, leni))

    sam.post(f"/entries/{entry.pk}/delete/")
    assert not Entry.objects.exists()


def test_photos_can_be_added_and_removed_when_editing(alex, leni):
    log(alex, leni, "viewing", "Keller.", photos=[photo(size=(40, 30))])
    entry = Entry.objects.get()
    old = entry.photos.get()

    alex.post(
        f"/entries/{entry.pk}/edit/",
        {
            "house": leni.pk,
            "kind": "viewing",
            "at": timezone.localtime(entry.at).strftime("%Y-%m-%dT%H:%M"),
            "text": "Keller.",
            "remove": [old.pk],
            "photos": [photo("neu.jpg", (40, 30))],
        },
    )

    assert [p.pk for p in entry.photos.all()] != [old.pk]
    assert entry.photos.count() == 1


# S4: a viewing moves the status


def test_a_future_viewing_schedules_it(alex, leni):
    soon = (timezone.localtime() + dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")

    log(alex, leni, "viewing", "Termin mit Frau Huber.", soon)

    leni.refresh_from_db()
    assert leni.status == House.Status.VIEWING_SCHEDULED
    assert leni.status_changes.first().user is None  # by nestlog


def test_a_past_viewing_marks_it_viewed(alex, leni):
    log(alex, leni, "viewing", "Keller trocken.", "2026-12-01T10:30")

    leni.refresh_from_db()
    assert leni.status == House.Status.VIEWED


def test_a_house_further_along_keeps_its_status(alex, leni):
    leni.status = House.Status.SHORTLISTED
    leni.save()

    log(alex, leni, "viewing", "Zweite Besichtigung.", "2026-12-01T10:30")

    leni.refresh_from_db()
    assert leni.status == House.Status.SHORTLISTED


def test_a_note_or_call_changes_no_status(alex, leni):
    log(alex, leni, "note")
    log(alex, leni, "call", with_whom="Petra Huber")

    leni.refresh_from_db()
    assert leni.status == House.Status.DOCUMENTS_RECEIVED


# S5: the analysis


def test_the_analysis_reads_the_notes_and_photos(alex, leni, analyst):
    log(
        alex,
        leni,
        "call",
        "Ölheizung, Tank 2010 gereinigt.",
        "2026-12-03T17:15",
        with_whom="Petra Huber",
    )
    log(alex, leni, "viewing", "Riss im Keller.", "2026-12-05T10:30", photos=[photo(size=(40, 30))])

    analysis = analyse_house(leni)

    sent = analyst.inputs[0]
    assert "## Our notes (oldest first)" in sent.text
    assert sent.text.index("Ölheizung") < sent.text.index("Riss im Keller")
    assert "Call with Petra Huber" in sent.text
    assert len(sent.images) == 1
    assert analysis.inputs["entry_ids"] == list(
        Entry.objects.order_by("at").values_list("pk", flat=True)
    )


def test_our_photos_come_first_and_40_images_in_all(alex, leni, analyst):
    log(
        alex,
        leni,
        "viewing",
        "Viele Fotos.",
        photos=[photo(f"{n}.jpg", (40, 30), "red") for n in range(30)],
    )

    analyse_house(leni)

    images = analyst.inputs[0].images
    assert len(images) == 30
    assert Image.open(io.BytesIO(images[0])).getpixel((0, 0))[0] > 200  # red: ours


def test_a_new_entry_shows_up_as_new_since_the_analysis(alex, leni, analyst):
    analyse_house(leni)
    log(alex, leni, "note")

    page = alex.get(f"/houses/{leni.pk}/").text

    assert "New since this analysis: 1 note." in page
    assert not leni.analyses.filter(state="pending").exists()  # no new analysis by itself
