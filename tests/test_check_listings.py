import datetime as dt
import io

import pytest
from django.utils import timezone
from PIL import Image

from nestlog.core.listing_check import check_listings
from tests.test_houses import add
from tests.willhaben_pages import PHOTOS, URL, listing_page

pytestmark = pytest.mark.django_db

DAY1 = dt.date(2026, 12, 6)
DAY2 = dt.date(2026, 12, 7)
DAY3 = dt.date(2026, 12, 8)


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(buffer, "JPEG")
    return buffer.getvalue()


def color_of(response):
    return Image.open(io.BytesIO(b"".join(response.streaming_content))).getpixel((0, 0))


@pytest.fixture
def listing(willhaben):
    willhaben[URL] = (200, listing_page().encode())
    willhaben[PHOTOS[0]] = (200, jpeg("red"))
    willhaben[PHOTOS[1]] = (200, jpeg("blue"))
    return willhaben


def watched_house(client, **fields):
    """A house entered by hand with only a title and the willhaben link."""
    empty = {"address": "", "price": "", "living_area": "", "plot_area": "", "rooms": ""}
    return add(client, title="Haus am Bach", listing_url=URL, **{**empty, **fields})["Location"]


def history_rows(page, source="Listing"):
    return page.count(f'<td class="muted">{source}</td>')


def test_first_check_fills_in_the_house(alex, listing):
    house = watched_house(alex)

    check_listings(DAY1)

    page = alex.get(house).text
    for expected in [
        "2511 Beispielsdorf",
        "approximate",
        "€ 554.000",
        "120,11 m²",
        "327 m²",
        "1926",
        "Gasheizung",
        "88 kWh/m²a",
        "Ruhige Lage.",
        "as of 06.12.2026",
    ]:
        assert expected in page, expected
    assert history_rows(page) == 1


def test_listing_photos_are_kept_and_the_first_becomes_the_house_photo(alex, listing):
    house = watched_house(alex)

    check_listings(DAY1)

    assert page_photo_count(alex, house) == 2
    blue = color_of(alex.get(f"{house}listing-photos/2/"))
    assert blue[2] > 200 and blue[0] < 60
    red = color_of(alex.get(f"{house}photo/"))
    assert red[0] > 200 and red[2] < 60


def page_photo_count(client, house):
    return client.get(house).text.count(f'src="{house}listing-photos/')


def test_a_photo_that_cannot_be_downloaded_is_skipped(alex, listing):
    del listing[PHOTOS[0]]
    house = watched_house(alex)

    check_listings(DAY1)

    assert page_photo_count(alex, house) == 1


def test_values_entered_by_hand_win(alex, listing):
    house = watched_house(
        alex, address="Hauptstraße 5, 2511 Beispielsdorf", living_area="130", price="549000"
    )

    check_listings(timezone.localdate())

    page = alex.get(house).text
    assert "Haus am Bach" in page
    assert "Hauptstraße 5, 2511 Beispielsdorf" in page
    assert "approximate" not in page
    assert "130 m²" in page
    assert "120,11 m²" not in page
    assert "1926" in page
    assert '<span class="now">€ 554.000</span>' in page
    assert '<span class="was">€ 549.000</span>' in page


def test_address_typed_by_hand_is_no_longer_approximate(alex, listing):
    house = watched_house(alex)
    check_listings(DAY1)

    alex.post(f"{house}edit/", {"title": "Haus am Bach", "address": "Hauptstraße 5, 2511 B."})

    assert "approximate" not in alex.get(house).text


def test_an_unchanged_listing_adds_nothing(alex, listing):
    house = watched_house(alex)
    check_listings(DAY1)

    check_listings(DAY2)

    page = alex.get(house).text
    assert history_rows(page) == 1
    assert "as of 06.12.2026" in page
    assert "checked 07.12.2026" in page


def test_a_price_drop_is_recorded(alex, listing):
    house = watched_house(alex)
    check_listings(DAY1)
    listing[URL] = (200, listing_page(attributes={"PRICE": "529000"}).encode())

    check_listings(DAY2)

    page = alex.get(house).text
    assert history_rows(page) == 2
    assert '<span class="now">€ 529.000</span>' in page
    assert '<span class="was">€ 554.000</span>' in page
    assert "07.12.2026" in page


def test_a_changed_description_is_a_new_snapshot_without_new_downloads(alex, listing):
    house = watched_house(alex)
    check_listings(DAY1)
    listing[URL] = (200, listing_page(attributes={"DESCRIPTION": "Neuer Text."}).encode())
    listing.requests.clear()

    check_listings(DAY2)

    page = alex.get(house).text
    assert "Neuer Text." in page
    assert "as of 07.12.2026" in page
    assert listing.requests == [URL]
    assert page_photo_count(alex, house) == 2


def test_a_listing_is_checked_once_per_day(alex, listing):
    watched_house(alex)
    check_listings(DAY1)
    listing.requests.clear()

    check_listings(DAY1)

    assert listing.requests == []


@pytest.mark.parametrize(
    "answer",
    [(404, b"Not found"), (200, listing_page(status="sold").encode())],
    ids=["gone", "inactive"],
)
def test_a_listing_that_is_gone_is_marked_offline_until_it_returns(alex, listing, answer):
    house = watched_house(alex)
    check_listings(DAY1)
    good = listing[URL]
    listing[URL] = answer

    check_listings(DAY2)

    assert "offline since 07.12.2026" in alex.get(house).text
    assert "offline" in alex.get("/").text
    assert '<span class="now">€ 554.000</span>' in alex.get(house).text

    listing[URL] = good
    check_listings(DAY3)

    assert "offline" not in alex.get(house).text


@pytest.mark.parametrize(
    "answer",
    [(200, b"<html>Wartung</html>"), (500, b"Server error"), (200, TimeoutError("timed out"))],
    ids=["unreadable", "server-error", "network-error"],
)
def test_a_read_failure_is_shown_since_its_first_day_until_a_read_works(alex, listing, answer):
    house = watched_house(alex)
    check_listings(DAY1)
    good = listing[URL]
    listing[URL] = answer

    check_listings(DAY2)
    check_listings(DAY3)

    page = alex.get(house).text
    assert "Could not read the listing since 07.12.2026" in page
    assert '<span class="now">€ 554.000</span>' in page

    listing[URL] = good
    check_listings(DAY3 + dt.timedelta(days=1))

    assert "Could not read the listing" not in alex.get(house).text


def test_houses_without_a_willhaben_link_are_not_checked(alex, willhaben):
    add(alex, listing_url="https://www.immobilienscout24.at/expose/123456789")
    add(alex, listing_url="")

    check_listings(DAY1)

    assert willhaben.requests == []


@pytest.mark.parametrize("status", ["rejected", "bought"])
def test_rejected_and_bought_houses_are_not_checked(alex, sam, listing, status):
    from tests.test_status import set_status, vote

    house = watched_house(alex)
    if status == "bought":
        vote(alex, house, "up")
        vote(sam, house, "up")
        set_status(alex, house, "offer_made")
    set_status(alex, house, status, "Nein")

    check_listings(DAY1)

    assert listing.requests == []


def test_a_reopened_house_is_checked_again(alex, listing):
    from tests.test_status import set_status

    house = watched_house(alex)
    set_status(alex, house, "rejected", "Nein")
    alex.post(f"{house}reopen/", {"note": "Doch"})

    check_listings(DAY1)

    assert listing.requests[0] == URL
