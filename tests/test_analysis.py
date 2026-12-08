import io
from decimal import Decimal

import pytest
from PIL import Image

from nestlog.core.analysis import analyse_house
from nestlog.core.listing_check import check_listings
from nestlog.core.llm import AnalysisError
from nestlog.core.models import House
from tests.test_check_listings import DAY1, listing, watched_house  # noqa: F401
from tests.willhaben_pages import PHOTOS, URL, listing_page

pytestmark = pytest.mark.django_db


@pytest.fixture
def house(alex, listing):  # noqa: F811
    alex.post(
        "/criteria/",
        {"max_price": "600000", "comfortable_price": "520000", "deal_breakers": "Ölheizung"},
    )
    url = watched_house(alex, notes="Tipp von Bekannten")
    check_listings(DAY1)
    return House.objects.get(pk=url.strip("/").split("/")[-1])


def test_the_analysis_is_stored_as_a_new_version(house, analyst):
    analysis = analyse_house(house)

    assert analysis.version == 1
    assert analysis.verdict == "+"
    assert analysis.summary.startswith("Gepflegtes Einfamilienhaus")
    assert analysis.questions == analyst.reply["questions_for_makler"]
    assert analysis.advice == analyst.reply["advice"]
    assert analysis.verdict_reason == "Passt zu Budget und Region."
    assert analysis.model == "claude-opus-5-5"
    assert analyse_house(house).version == 2


def test_tokens_and_cost_are_recorded(house, analyst):
    analysis = analyse_house(house)

    assert (analysis.input_tokens, analysis.output_tokens) == (40000, 3000)
    # Opus 5.5: $4 per million input, $20 per million output tokens.
    assert analysis.cost_usd == Decimal("0.2200")


def test_a_cut_off_answer_still_records_what_was_billed(house, analyst):
    analyst.error = AnalysisError(
        "The answer was too long and got cut off.",
        model="claude-opus-5-5",
        usage={"input_tokens": 60000, "output_tokens": 16000},
    )

    analysis = analyse_house(house)

    assert analysis.state == "failed"
    assert (analysis.input_tokens, analysis.output_tokens) == (60000, 16000)
    assert analysis.cost_usd == Decimal("0.5600")
    assert analysis.version is None


def test_a_failure_without_an_answer_costs_nothing(house, analyst):
    analyst.error = AnalysisError("Could not reach the provider.")

    analysis = analyse_house(house)

    assert analysis.cost_usd is None and analysis.input_tokens == 0


def test_an_answer_missing_fields_still_records_what_was_billed(house, analyst):
    analyst.reply = {"summary": "nur das"}

    analysis = analyse_house(house)

    assert analysis.state == "failed" and analysis.error == "Unexpected answer."
    assert analysis.cost_usd == Decimal("0.2200")


def test_the_model_sees_criteria_listing_notes_and_prices(house, analyst):
    analyse_house(house)

    text = analyst.inputs[0].text
    for expected in [
        "Haus mit Garten in Beispielsdorf",  # listing title
        "Ruhige Lage.",  # listing description
        "120.11",  # living area
        "Tipp von Bekannten",  # our notes
        "554000",  # price history
        "600000",  # maximum budget
        "Ölheizung",  # deal-breaker
    ]:
        assert expected in text, expected


def test_the_model_sees_the_listing_photos_downscaled(house, analyst, listing):  # noqa: F811
    analyse_house(house)

    images = analyst.inputs[0].images
    assert len(images) == len(PHOTOS)
    assert Image.open(io.BytesIO(images[0])).format == "JPEG"


def test_at_most_20_photos_are_sent(alex, analyst, willhaben):
    many = [f"https://cache.willhaben.at/mmo/0/1/{i}.jpg" for i in range(25)]
    willhaben[URL] = (200, listing_page(photos=many).encode())
    big = io.BytesIO()
    Image.new("RGB", (3000, 2000), "green").save(big, "JPEG")
    for url in many:
        willhaben[url] = (200, big.getvalue())
    watched_house(alex)
    check_listings(DAY1)

    analyse_house(House.objects.get())

    images = analyst.inputs[0].images
    assert len(images) == 20
    assert max(Image.open(io.BytesIO(images[0])).size) == 1024


def test_the_inputs_are_recorded(house, analyst):
    analysis = analyse_house(house)

    assert analysis.inputs["photos"] == len(PHOTOS)
    assert analysis.inputs["snapshot"] == "06.12.2026"
    assert analysis.inputs["criteria"] is True


def test_the_valuation_assumptions_are_stored(house, analyst):
    analysis = analyse_house(house)

    assert analysis.valuation["construction_cost_eur_m2"] == 2900
    assert analysis.valuation["condition_factor"] == 0.6


def test_the_model_is_told_the_official_land_price(house, analyst, willhaben):
    import datetime as dt

    from nestlog.core.land_prices import update_land_prices
    from tests.land_price_files import land_price_ods

    ods = "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise{}.ods"
    willhaben[ods.format(2026)] = (404, b"")
    willhaben[ods.format(2025)] = (200, land_price_ods())
    update_land_prices(dt.date(2026, 12, 7))

    analyse_house(house)

    text = analyst.inputs[0].text
    assert "Official land price: 289.0 €/m² (district average Baden" in text
    assert "land_price_eur_m2 null" in text


def test_without_an_official_land_price_the_model_proposes_one(house, analyst):
    analyse_house(house)

    assert "No official land price is known" in analyst.inputs[0].text
