import pytest

from tests.test_houses import add

pytestmark = pytest.mark.django_db

EDIT = {
    "title": "Bungalow mit Garten",
    "address": "Hauptplatz 1, 3430 Tulln",
    "living_area": "110",
    "plot_area": "650.5",
    "rooms": "3.5",
    "year_built": "1978",
    "heating": "Gas, Fußbodenheizung",
    "hwb": "142.3",
    "notes": "Garten nach Süden",
}


def test_edit_form_is_filled_in_and_has_no_price(alex):
    house = add(alex)["Location"]

    page = alex.get(f"{house}edit/").text

    assert 'value="Einfamilienhaus am Waldrand"' in page
    assert 'name="year_built"' in page
    assert 'name="price"' not in page


def test_edited_address_and_facts_are_shown(alex):
    house = add(alex)["Location"]

    response = alex.post(f"{house}edit/", EDIT)

    assert response.status_code == 302
    assert response["Location"] == house
    page = alex.get(house).text
    assert "Bungalow mit Garten" in page
    assert "Hauptplatz 1, 3430 Tulln" in page
    assert "650,5 m²" in page
    assert "3,5" in page
    assert "1978" in page
    assert "Gas, Fußbodenheizung" in page
    assert "142,3 kWh/m²a" in page
    assert "Garten nach Süden" in page


def test_maps_link_searches_for_the_address(alex):
    house = add(alex)["Location"]
    alex.post(f"{house}edit/", EDIT)

    page = alex.get(house).text

    assert (
        'href="https://www.google.com/maps/search/?api=1&amp;query=Hauptplatz%201%2C%203430%20Tulln"'
        in page
    )


def test_a_town_alone_is_a_valid_address(alex):
    house = add(alex)["Location"]
    alex.post(f"{house}edit/", {**EDIT, "address": "Tulln an der Donau"})

    page = alex.get(house).text

    assert "query=Tulln%20an%20der%20Donau" in page


def test_no_maps_link_without_address(alex):
    house = add(alex, address="")["Location"]

    assert "google.com/maps" not in alex.get(house).text


def test_edit_keeps_the_price(alex):
    house = add(alex, price="549000")["Location"]

    alex.post(f"{house}edit/", EDIT)

    assert '<span class="now">€ 549.000</span>' in alex.get(house).text


def test_invalid_edit_shows_errors(alex):
    house = add(alex)["Location"]

    response = alex.post(f"{house}edit/", {**EDIT, "title": "", "year_built": "1066"})

    assert response.status_code == 200
    assert "This field is required." in response.text
    assert "Ensure this value is greater than or equal to 1800." in response.text
