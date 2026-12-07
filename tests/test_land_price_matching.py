import datetime as dt
from decimal import Decimal

import pytest

from nestlog.core.land_prices import update_land_prices
from nestlog.core.listing_check import check_listings
from nestlog.core.models import House
from nestlog.core.valuation import land_price_for
from tests.land_price_files import SHEETS, land_price_ods
from tests.test_check_listings import DAY1, watched_house
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

ODS = "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise{}.ods"
VIENNA = {
    "Wien": [
        ("922", "Wien 22.,Donaustadt", "", "Bezirksdurchschnitt", "801,6"),
    ],
}


@pytest.fixture
def prices(willhaben):
    sheets = {**SHEETS, **VIENNA}
    willhaben[ODS.format(2026)] = (404, b"")
    willhaben[ODS.format(2025)] = (200, land_price_ods(sheets=sheets))
    update_land_prices(dt.date(2026, 12, 7))
    return willhaben


def house_from_listing(client, willhaben, **location):
    willhaben[URL] = (200, listing_page(photos=[], **location).encode())
    watched_house(client)
    check_listings(DAY1)
    return House.objects.get()


def test_the_listings_municipality_gives_the_price(alex, prices):
    house = house_from_listing(alex, prices, town="Pfaffstätten", district="Baden")

    price = land_price_for(house)

    assert (price.eur_per_m2, price.label) == (Decimal("512.7"), "Pfaffstätten")
    assert price.source == "Statistik Austria, Baugrundstückspreise 2025"


def test_an_unknown_municipality_falls_back_to_the_district(alex, prices):
    house = house_from_listing(alex, prices, town="Langenrohr", district="Tulln")

    price = land_price_for(house)

    assert (price.eur_per_m2, price.label) == (Decimal("237.5"), "district average Tulln")


def test_vienna_uses_the_district_from_the_postcode(alex, prices):
    house = house_from_listing(
        alex, prices, town="Wien", district="Wien", province="Wien", post_code="1220"
    )

    assert land_price_for(house).eur_per_m2 == Decimal("801.6")


def test_no_match_means_no_official_price(alex, prices):
    house = house_from_listing(alex, prices, town="Irgendwo", district="Nirgends")

    assert land_price_for(house) is None


def test_a_municipality_can_be_picked_by_hand(alex, prices):
    house = House.objects.create(title="Haus von Bekannten")

    page = alex.get(f"/houses/{house.pk}/edit/").text
    assert 'name="municipality"' in page
    assert '<option value="Tulln an der Donau (Tulln, Niederösterreich)">' in page

    alex.post(
        f"/houses/{house.pk}/edit/",
        {
            "title": "Haus von Bekannten",
            "municipality": "Tulln an der Donau (Tulln, Niederösterreich)",
        },
    )

    assert land_price_for(House.objects.get()).eur_per_m2 == Decimal("346.2")


def test_an_unknown_municipality_name_is_refused(alex, prices):
    house = House.objects.create(title="Haus")

    response = alex.post(f"/houses/{house.pk}/edit/", {"title": "Haus", "municipality": "Atlantis"})

    assert response.status_code == 200
    assert "Pick a municipality from the list." in response.text
