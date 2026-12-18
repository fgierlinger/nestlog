"""The willhaben link of a house: shown as a small link, and set or replaced on the edit
page, e.g. for a house made from a mail or by hand."""

import pytest

from nestlog.core.models import House
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

OTHER = (
    "https://www.willhaben.at/iad/immobilien/d/haus-kaufen/kaernten/klagenfurt/"
    "bungalow-am-see-987654321/"
)


@pytest.fixture
def leni():
    return House.objects.create(title="Haus Leni", status=House.Status.INQUIRED)


@pytest.fixture
def online(willhaben):
    willhaben[URL] = (200, listing_page(photos=[]).encode())
    willhaben[OTHER] = (
        200,
        listing_page(listing_id="987654321", title="Bungalow am See", photos=[]).encode(),
    )
    return willhaben


def edit(client, house, url, **fields):
    return client.post(
        f"/houses/{house.pk}/edit/", {"title": house.title, "listing_url": url, **fields}
    )


def test_the_edit_page_has_the_link_field(alex, leni):
    page = alex.get(f"/houses/{leni.pk}/edit/").text

    assert 'name="listing_url"' in page
    assert "willhaben link" in page


def test_a_link_added_later_is_read_at_once(alex, leni, online):
    response = edit(alex, leni, URL)

    assert response["Location"] == f"/houses/{leni.pk}/"
    listing = leni.listings.get()
    assert (listing.url, listing.willhaben_id) == (URL, "1234567890")
    assert listing.latest_snapshot is not None
    assert online.requests == [URL]


def test_a_link_can_be_replaced(alex, leni, online):
    edit(alex, leni, URL)

    edit(alex, leni, OTHER)

    listing = leni.listings.get()
    assert (listing.url, listing.willhaben_id) == (OTHER, "987654321")
    assert listing.latest_snapshot.title == "Bungalow am See"


def test_the_same_link_again_reads_nothing(alex, leni, online):
    edit(alex, leni, URL)
    online.requests.clear()

    edit(alex, leni, URL)

    assert online.requests == []


def test_an_empty_field_keeps_the_link(alex, leni, online):
    edit(alex, leni, URL)

    edit(alex, leni, "")

    assert leni.listings.get().url == URL


def test_only_willhaben_links(alex, leni, online):
    response = edit(alex, leni, "https://www.example.org/haus-1/")

    assert response.status_code == 200
    assert "Paste the link of a willhaben listing." in response.text
    assert not leni.listings.exists()


def test_a_listing_of_another_house_is_refused(alex, leni, online):
    other = House.objects.create(title="Haus am Bach")
    other.listings.create(url=URL, willhaben_id="1234567890")

    response = edit(alex, leni, URL)

    assert "This listing already belongs to Haus am Bach." in response.text
    assert not leni.listings.exists()


def test_the_house_page_has_a_small_willhaben_link(alex, leni, online):
    edit(alex, leni, URL)

    page = alex.get(f"/houses/{leni.pk}/").text

    assert f'<a class="small" href="{URL}" target="_blank" rel="noopener">willhaben ↗</a>' in page
