import datetime as dt

import pytest
from django.utils import timezone

from tests.test_houses import add

pytestmark = pytest.mark.django_db


def new_house(client, price="500000"):
    return add(client, price=price)["Location"]


def enter_price(client, house_url, price, date):
    return client.post(f"{house_url}prices/", {"price": price, "date": date})


def test_new_price_becomes_current_and_original_stays(alex):
    house = new_house(alex)

    response = enter_price(alex, house, "475000", timezone.localdate().isoformat())

    assert response.status_code == 302
    assert response["Location"] == house
    page = alex.get(house).text
    assert '<span class="was">€ 500.000</span>' in page
    assert '<span class="now">€ 475.000</span>' in page


def test_list_shows_original_price_struck_through_and_the_drop(alex):
    house = new_house(alex)
    enter_price(alex, house, "475000", timezone.localdate().isoformat())

    page = alex.get("/").text

    assert '<span class="was">€ 500.000</span>' in page
    assert '<span class="now">€ 475.000</span>' in page
    assert "−5,0 %" in page


def test_history_is_newest_first_with_austrian_dates(alex):
    house = new_house(alex)
    enter_price(alex, house, "480000", "2026-11-03")
    enter_price(alex, house, "490000", "2026-10-01")

    page = alex.get(house).text

    today = timezone.localdate().strftime("%d.%m.%Y")
    assert page.index(today) < page.index("03.11.2026") < page.index("01.10.2026")
    assert "Entered by hand" in page


def test_a_back_dated_price_does_not_replace_the_current_one(alex):
    house = new_house(alex)

    enter_price(alex, house, "450000", (timezone.localdate() - dt.timedelta(days=30)).isoformat())

    page = alex.get(house).text
    assert '<span class="now">€ 500.000</span>' in page
    assert '<span class="was">€ 450.000</span>' in page


def test_price_needs_a_value(alex):
    house = new_house(alex)

    response = enter_price(alex, house, "", timezone.localdate().isoformat())

    assert response.status_code == 200
    assert "This field is required." in response.text
