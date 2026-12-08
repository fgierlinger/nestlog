"""Slice 5d-2: an exact address found in a mail or document is offered, never applied by itself."""

import re

import pytest

from nestlog.core import facts
from nestlog.core.analysis import analyse_house
from nestlog.core.llm import SCHEMA, SYSTEM
from nestlog.core.models import House

pytestmark = pytest.mark.django_db

FOUND = {"found_in": "29.09.2026", "address": "Wiesengasse 16, 9020 Klagenfurt"}


@pytest.fixture
def leni(user):
    """An address typed by hand: a different one found later is only offered."""
    house = House.objects.create(
        title="Einfamilienhaus Leni",
        address="9020 Klagenfurt",
        address_precision=House.Precision.EXACT,
    )
    facts.record(house, "address", facts.Source.USER, user=user)
    return house


def notice(page):
    if 'id="address-suggestion"' not in page:
        return None
    start = page.index('id="address-suggestion"')
    return re.sub(r"<(?!/?button)[^>]+>", "", page[start : page.index("</div>", start)])


def analysed(house, analyst, found=FOUND):
    analyst.reply = {**analyst.reply, "address": found}
    analyse_house(house)


def test_the_model_is_asked_for_an_exact_address_and_where_it_was_found():
    assert SCHEMA["properties"]["address"]["required"] == ["found_in", "address"]
    assert "address" in SCHEMA["required"]
    assert "house number" in SYSTEM


def test_a_found_address_is_offered_with_use_and_dismiss(alex, leni, analyst):
    analysed(leni, analyst)

    box = notice(alex.get(f"/houses/{leni.pk}/").text)

    assert "Address in the mail of 29.09.2026: Wiesengasse 16, 9020 Klagenfurt" in box
    assert ">Use<" in box and ">Dismiss<" in box
    leni.refresh_from_db()
    assert leni.address == "9020 Klagenfurt"  # never by itself


def test_use_sets_the_address_as_exact(alex, leni, analyst):
    analysed(leni, analyst)

    response = alex.post(f"/houses/{leni.pk}/address/", {"action": "use"})

    assert response.status_code == 302
    leni.refresh_from_db()
    assert leni.address == "Wiesengasse 16, 9020 Klagenfurt"
    assert leni.address_precision == House.Precision.EXACT
    assert notice(alex.get(f"/houses/{leni.pk}/").text) is None


def test_dismiss_hides_it_for_good(alex, leni, analyst):
    analysed(leni, analyst)

    alex.post(f"/houses/{leni.pk}/address/", {"action": "dismiss"})
    analysed(leni, analyst)  # found again in the next analysis

    assert notice(alex.get(f"/houses/{leni.pk}/").text) is None
    leni.refresh_from_db()
    assert leni.address == "9020 Klagenfurt"


def test_a_different_address_found_later_is_offered_again(alex, leni, analyst):
    analysed(leni, analyst)
    alex.post(f"/houses/{leni.pk}/address/", {"action": "dismiss"})

    analysed(
        leni, analyst, {"found_in": "Exposé.pdf", "address": "Wiesengasse 18, 9020 Klagenfurt"}
    )

    box = notice(alex.get(f"/houses/{leni.pk}/").text)
    assert "Address in Exposé.pdf: Wiesengasse 18, 9020 Klagenfurt" in box


def test_no_notice_when_it_is_the_current_address(alex, leni, analyst):
    leni.address = "Wiesengasse  16 9020 klagenfurt"
    leni.save()

    analysed(leni, analyst)

    assert notice(alex.get(f"/houses/{leni.pk}/").text) is None


def test_no_notice_when_nothing_was_found(alex, leni, analyst):
    analysed(leni, analyst, {"found_in": "", "address": ""})

    assert notice(alex.get(f"/houses/{leni.pk}/").text) is None


def test_a_later_analysis_that_finds_none_keeps_the_offer(alex, leni, analyst):
    analysed(leni, analyst)
    analysed(leni, analyst, {"found_in": "", "address": ""})

    assert "Wiesengasse 16" in notice(alex.get(f"/houses/{leni.pk}/").text)


def test_using_it_is_post_only(alex, leni, analyst):
    analysed(leni, analyst)

    alex.get(f"/houses/{leni.pk}/address/?action=use")

    leni.refresh_from_db()
    assert leni.address == "9020 Klagenfurt"
