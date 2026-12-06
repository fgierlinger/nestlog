import pytest

pytestmark = pytest.mark.django_db

HOUSE = {
    "title": "Einfamilienhaus am Waldrand",
    "address": "Waldgasse 12, 2102 Bisamberg",
    "listing_url": "",
    "price": "549000",
    "living_area": "128.5",
    "plot_area": "780",
    "rooms": "5",
    "notes": "Tipp von Bekannten",
}


def add(client, **changes):
    return client.post("/houses/new/", {**HOUSE, **changes})


def test_added_house_has_its_own_page(alex):
    response = add(alex)

    assert response.status_code == 302
    page = alex.get(response["Location"]).text
    assert "Einfamilienhaus am Waldrand" in page
    assert "Waldgasse 12, 2102 Bisamberg" in page
    assert "€ 549.000" in page
    assert "128,5 m²" in page
    assert "780 m²" in page
    assert "Tipp von Bekannten" in page
    assert "Watching" in page


def test_added_house_is_listed(alex):
    add(alex)

    page = alex.get("/").text
    assert "No houses yet" not in page
    assert "Einfamilienhaus am Waldrand" in page
    assert "€ 549.000" in page
    assert "128,5 m²" in page
    assert "780 m² plot" in page
    assert "5 rooms" in page


def test_add_form_is_shown(alex):
    page = alex.get("/houses/new/").text

    assert "Add a house" in page
    assert 'name="title"' in page


def test_house_needs_a_title(alex):
    response = add(alex, title="")

    assert response.status_code == 200
    assert "This field is required." in response.text
    assert "No houses yet" in alex.get("/").text


def test_areas_and_price_cannot_be_negative(alex):
    response = add(alex, living_area="-5", price="-1")

    assert response.status_code == 200
    assert response.text.count("Ensure this value is greater than or equal to 0.") == 2


def test_only_the_title_is_required(alex):
    response = add(alex, address="", price="", living_area="", plot_area="", rooms="", notes="")

    assert response.status_code == 302
    assert "Price unknown" in alex.get(response["Location"]).text


LISTING = (
    "https://www.willhaben.at/iad/immobilien/d/haus-kaufen/niederoesterreich/korneuburg/"
    "einfamilienhaus-am-waldrand-998877665/"
)


def test_listing_link_is_shown_on_the_house(alex):
    house = add(alex, listing_url=LISTING)["Location"]

    page = alex.get(house).text
    assert f'href="{LISTING}"' in page
    assert "willhaben 998877665" in page


def test_same_willhaben_listing_leads_to_the_existing_house(alex):
    first = add(alex, listing_url=LISTING)["Location"]

    response = add(
        alex, title="Doppelt", listing_url="https://www.willhaben.at/iad/object?adId=998877665"
    )

    assert response["Location"] == first
    page = alex.get(first).text
    assert "This listing is already in nestlog." in page
    assert "Doppelt" not in alex.get("/").text
