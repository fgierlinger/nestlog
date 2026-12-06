import io

import pytest
from django.utils import timezone
from PIL import Image

from tests.willhaben_pages import PHOTOS, URL, listing_page

pytestmark = pytest.mark.django_db


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.fixture
def listing(willhaben):
    willhaben[URL] = (200, listing_page().encode())
    willhaben[PHOTOS[0]] = (200, jpeg("red"))
    willhaben[PHOTOS[1]] = (200, jpeg("blue"))
    return willhaben


def paste(client, url=URL):
    return client.post("/houses/new/link/", {"url": url})


def color_of(response):
    return Image.open(io.BytesIO(b"".join(response.streaming_content))).getpixel((0, 0))


def test_pasted_link_creates_a_watched_house_with_the_listing_data(alex, listing):
    response = paste(alex)

    assert response.status_code == 302
    page = alex.get(response["Location"]).text
    for expected in [
        "Haus mit Garten in Beispielsdorf",
        "Watching",
        "2511 Beispielsdorf",
        "approximate",
        "€ 554.000",
        "120,11 m²",
        "327 m²",
        "1926",
        "Gasheizung",
        "88 kWh/m²a",
        "willhaben 1234567890",
        "Ruhige Lage.",
    ]:
        assert expected in page, expected
    assert '<td class="muted">Listing</td>' in page


def test_first_listing_photo_becomes_the_house_photo(alex, listing):
    house = paste(alex)["Location"]

    assert f'src="{house}photo/?v=' in alex.get("/").text
    red = color_of(alex.get(f"{house}photo/"))
    assert red[0] > 200 and red[2] < 60


def test_pasting_a_known_listing_leads_to_the_existing_house(alex, listing):
    first = paste(alex)["Location"]

    response = paste(alex, "https://www.willhaben.at/iad/object?adId=1234567890")

    assert response["Location"] == first
    assert "This listing is already in nestlog." in alex.get(first).text


@pytest.mark.parametrize(
    ("answer", "notice"),
    [
        ((200, b"<html>Wartung</html>"), "Could not read the listing since"),
        ((200, TimeoutError("timed out")), "Could not read the listing since"),
        ((404, b"Not found"), "offline since"),
    ],
    ids=["unreadable", "network-error", "offline"],
)
def test_a_listing_that_cannot_be_read_still_creates_the_house(alex, willhaben, answer, notice):
    willhaben[URL] = answer

    response = paste(alex)

    assert response.status_code == 302
    page = alex.get(response["Location"]).text
    assert "Haus mit garten in beispielsdorf" in page
    assert "Watching" in page
    assert "willhaben 1234567890" in page
    today = timezone.localdate().strftime("%d.%m.%Y")
    assert f"{notice} {today}" in page


def test_only_willhaben_links_can_be_pasted(alex, willhaben):
    response = paste(alex, "https://www.immobilienscout24.at/expose/123456789")

    assert response.status_code == 200
    assert "Only willhaben links can be read" in response.text
    assert "No houses yet" in alex.get("/").text
