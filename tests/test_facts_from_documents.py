"""The analysis fills empty key facts, the price and the address from mails and documents.

Who wins: your value (Edit) > the listing > the analysis.
"""

import re
from decimal import Decimal

import pytest

from nestlog.core import documents
from nestlog.core.analysis import analyse_house
from nestlog.core.llm import SCHEMA
from nestlog.core.models import House, PricePoint

pytestmark = pytest.mark.django_db

EXPOSE = "7008-239-Haus-Kauf-9020-Angebot.pdf"


def fact(value, found_in=EXPOSE):
    return {"value": value, "found_in": found_in}


NOTHING = {
    "living_area_m2": fact(None, ""),
    "plot_area_m2": fact(None, ""),
    "rooms": fact(None, ""),
    "year_built": fact(None, ""),
    "heating": fact("", ""),
    "hwb": fact(None, ""),
    "asking_price_eur": fact(None, ""),
    "contact_company": fact("", ""),
    "contact_person": fact("", ""),
    "contact_phone": fact("", ""),
    "contact_email": fact("", ""),
}
FOUND = {
    **NOTHING,
    "living_area_m2": fact(132.66),
    "year_built": fact(2022),
    "heating": fact("Fußbodenheizung, Luftwärmepumpe"),
    "hwb": fact(46),
    "asking_price_eur": fact(580000),
}
ADDRESS = {"found_in": EXPOSE, "address": "Heinrich-Heine-Gasse 29A, 9020 Klagenfurt am Wörthersee"}


@pytest.fixture
def klagenfurt():
    return House.objects.create(title="Einfamilienhaus in Klagenfurt")


def analysed(house, analyst, facts=FOUND, address=ADDRESS):
    analyst.reply = {**analyst.reply, "facts": facts, "address": address}
    analyse_house(house)
    house.refresh_from_db()


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def key_facts(client, house):
    page = client.get(f"/houses/{house.pk}/").text
    start = page.index("<h2>Key facts</h2>")
    return text(page[start : page.index("</section>", start)])


def test_the_model_is_asked_for_each_fact_and_where_it_was_found():
    facts = SCHEMA["properties"]["facts"]
    assert set(facts["required"]) == set(NOTHING)
    assert facts["properties"]["hwb"]["required"] == ["value", "found_in"]
    assert "facts" in SCHEMA["required"]


# S1: the analysis fills


def test_empty_facts_price_and_address_are_filled(klagenfurt, analyst):
    analysed(klagenfurt, analyst)

    assert klagenfurt.living_area == Decimal("132.66")
    assert klagenfurt.year_built == 2022
    assert klagenfurt.hwb == Decimal("46")
    assert klagenfurt.heating == "Fußbodenheizung, Luftwärmepumpe"
    assert klagenfurt.plot_area is None
    price = klagenfurt.prices.get()
    assert (price.price, price.source) == (580000, PricePoint.Source.DOCUMENT)
    assert klagenfurt.address == ADDRESS["address"]
    assert klagenfurt.address_precision == House.Precision.EXACT


def test_your_values_stay(alex, klagenfurt, analyst):
    alex.post(
        f"/houses/{klagenfurt.pk}/edit/",
        {
            "title": klagenfurt.title,
            "address": "Meine Gasse 1, 9020 Klagenfurt",
            "year_built": 2021,
        },
    )

    analysed(klagenfurt, analyst)

    assert klagenfurt.year_built == 2021
    assert klagenfurt.address == "Meine Gasse 1, 9020 Klagenfurt"
    assert klagenfurt.living_area == Decimal("132.66")  # still empty before, so filled


def test_an_approximate_address_from_the_listing_is_replaced(klagenfurt, analyst):
    klagenfurt.address = "9020 Klagenfurt"
    klagenfurt.address_precision = House.Precision.APPROXIMATE
    klagenfurt.save()

    analysed(klagenfurt, analyst)

    assert klagenfurt.address == ADDRESS["address"]
    assert klagenfurt.address_precision == House.Precision.EXACT


def test_listing_values_stay(klagenfurt, analyst):
    klagenfurt.living_area = Decimal("130")
    klagenfurt.save()
    klagenfurt.prices.create(date="2026-11-17", price=599000, source=PricePoint.Source.FETCHER)

    analysed(klagenfurt, analyst)

    assert klagenfurt.living_area == Decimal("130")
    assert klagenfurt.prices.count() == 1


def test_a_newer_analysis_updates_its_own_values(klagenfurt, analyst):
    analysed(klagenfurt, analyst)

    analysed(klagenfurt, analyst, {**FOUND, "hwb": fact(48)})

    assert klagenfurt.hwb == Decimal("48")


def test_nothing_found_changes_nothing(klagenfurt, analyst):
    analysed(klagenfurt, analyst, NOTHING, {"found_in": "", "address": ""})

    assert klagenfurt.living_area is None and klagenfurt.address == ""
    assert not klagenfurt.prices.exists()


@pytest.mark.parametrize(
    ("name", "value"),
    [("living_area_m2", -5), ("year_built", 1200), ("rooms", 400), ("asking_price_eur", 0)],
)
def test_impossible_values_are_ignored(klagenfurt, analyst, name, value):
    analysed(klagenfurt, analyst, {**NOTHING, name: fact(value)})

    assert (klagenfurt.living_area, klagenfurt.year_built, klagenfurt.rooms) == (None, None, None)
    assert not klagenfurt.prices.exists()


# S2: Edit marks your values


def test_edit_marks_changed_fields_as_yours_and_clearing_lets_the_analysis_fill(
    alex, klagenfurt, analyst
):
    analysed(klagenfurt, analyst)
    form = {"title": klagenfurt.title, "address": klagenfurt.address, "hwb": "50"}
    form.update(living_area="", year_built="2022", heating=klagenfurt.heating)

    alex.post(f"/houses/{klagenfurt.pk}/edit/", form)
    analysed(klagenfurt, analyst, {**FOUND, "hwb": fact(46), "living_area_m2": fact(131)})

    assert klagenfurt.hwb == Decimal("50")  # yours
    assert klagenfurt.living_area == Decimal("131")  # cleared, so filled again
    panel = key_facts(alex, klagenfurt)
    assert "50 kWh/m²a set by alex" in panel
    assert f"2022 ✦ from {EXPOSE}" in panel  # unchanged in Edit: still the analysis's


# S3: the panel


def test_the_panel_says_where_each_value_came_from(alex, klagenfurt, analyst):
    klagenfurt.rooms = 4
    klagenfurt.save()  # from before, source unknown
    analysed(klagenfurt, analyst)
    documents.add(b"%PDF-1.4 x", EXPOSE, "application/pdf", house=klagenfurt, kind="expose")

    panel = key_facts(alex, klagenfurt)

    assert "132,66 m² ✦ from the exposé" in panel or "132.66 m² ✦ from the exposé" in panel
    assert "Rooms 4 Built" in panel  # no hint
    page = alex.get(f"/houses/{klagenfurt.pk}/").text
    assert "recognized automatically" in page
    assert "✦ from the exposé" in text(page[page.index('class="address"') :][:800])


def test_a_mail_as_source_is_named_by_its_date(alex, klagenfurt, analyst):
    analysed(klagenfurt, analyst, {**NOTHING, "year_built": fact(2022, "17.11.2026")})

    assert "2022 ✦ from the mail of 17.11.2026" in key_facts(alex, klagenfurt)


# S4: the page reloads once the analysis is done


def test_the_last_poll_reloads_the_page(alex, klagenfurt, analyst):
    analysed(klagenfurt, analyst)

    response = alex.get(f"/houses/{klagenfurt.pk}/analysis/")

    assert response["HX-Refresh"] == "true"
