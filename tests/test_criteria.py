import re

import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db

CRITERIA = {
    "max_price": "600000",
    "comfortable_price": "520000",
    "financing": "Eigenmittel 150.000, Kredit fix 25 Jahre",
    "region": "Tullnerfeld, Korneuburg, Mödling",
    "commute": "Wien Hauptbahnhof unter 45 Minuten mit Öffis",
    "must_haves": "Garten, 4 Zimmer",
    "nice_to_haves": "Keller, Photovoltaik",
    "deal_breakers": "Hauptstraße, Ölheizung",
}


def save(client, **changes):
    return client.post("/criteria/", {**CRITERIA, **changes})


def test_criteria_are_empty_at_first(alex):
    page = alex.get("/criteria/").text

    assert "Search criteria" in page
    assert "Not set yet" in page
    assert 'name="max_price"' in page


def test_criteria_saved_by_one_are_seen_by_the_other(alex, sam):
    response = save(sam)

    assert response.status_code == 302
    page = alex.get("/criteria/").text
    assert 'value="600000"' in page
    assert 'value="520000"' in page
    for text in [CRITERIA["financing"], CRITERIA["commute"], CRITERIA["deal_breakers"]]:
        assert text in page


def test_last_change_shows_who_and_when(alex, sam):
    save(alex)
    save(sam, must_haves="Garten, 5 Zimmer")

    page = alex.get("/criteria/").text

    now = timezone.localtime()
    assert re.search(rf"Last changed by sam, {now:%d.%m.%Y}, \d\d:\d\d", page)
    assert "Garten, 5 Zimmer" in page


def test_saving_does_not_promise_new_verdicts(alex):
    assert "regenerates" not in alex.get("/criteria/").text


def test_comfortable_price_cannot_exceed_the_maximum(alex):
    response = save(alex, comfortable_price="650000")

    assert response.status_code == 200
    assert "The comfortable price cannot be above the maximum." in response.text
    assert "Not set yet" in alex.get("/criteria/").text


def test_budgets_are_whole_positive_euros(alex):
    response = save(alex, max_price="-1", comfortable_price="500000.5")

    assert response.status_code == 200
    assert "Ensure this value is greater than or equal to 0." in response.text
    assert "Enter a whole number." in response.text


def test_every_field_is_optional(alex):
    response = save(alex, **{name: "" for name in CRITERIA})

    assert response.status_code == 302


def test_criteria_are_linked_from_the_top_bar(alex):
    page = alex.get("/").text

    assert 'href="/criteria/"' in page
