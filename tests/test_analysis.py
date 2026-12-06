import io
from decimal import Decimal

import pytest
from PIL import Image

from nestlog.core.analysis import analyse_house
from nestlog.core.listing_check import check_listings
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
