from decimal import Decimal

import pytest

from nestlog.core.willhaben import ListingParseError, parse_listing
from tests.willhaben_pages import PHOTOS, listing_page


def test_reads_a_complete_listing():
    listing = parse_listing(listing_page())

    assert listing.listing_id == "1234567890"
    assert listing.title == "Haus mit Garten in Beispielsdorf"
    assert listing.active is True
    assert listing.price == 554000
    assert listing.living_area == Decimal("120.11")
    assert listing.plot_area == Decimal("327")
    assert listing.rooms == Decimal("5")
    assert listing.year_built == 1926
    assert listing.heating == "Gasheizung"
    assert listing.hwb == Decimal("88")
    assert listing.hwb_class == "C"
    assert listing.address == "2511 Beispielsdorf"
    assert listing.description == "Schönes Haus mit Garten.\n\nRuhige Lage."
    assert listing.photo_urls == PHOTOS


def test_street_is_part_of_the_address_when_given():
    listing = parse_listing(listing_page(attributes={"LOCATION/ADDRESS_1": "Hauptstraße 5"}))

    assert listing.address == "Hauptstraße 5, 2511 Beispielsdorf"


def test_missing_fields_are_none():
    page = listing_page(
        attributes={
            "PRICE": None,
            "ENERGY_HWB": None,
            "ENERGY_HWB_CLASS": None,
            "NO_OF_ROOMS": None,
            "ESTATE_PRICE/ONENQUIRY": "Preis auf Anfrage",
        },
        photos=[],
    )

    listing = parse_listing(page)

    assert listing.price is None
    assert listing.hwb is None
    assert listing.hwb_class == ""
    assert listing.rooms is None
    assert listing.photo_urls == []


def test_a_listing_that_is_not_active_is_marked():
    assert parse_listing(listing_page(status="sold")).active is False


@pytest.mark.parametrize(
    "html",
    [
        "<html><body>Wartungsarbeiten</body></html>",
        '<script id="__NEXT_DATA__" type="application/json">{"props": {"pageProps": {}}}</script>',
        '<script id="__NEXT_DATA__" type="application/json">{not json</script>',
    ],
)
def test_a_page_without_listing_data_is_a_parse_error(html):
    with pytest.raises(ListingParseError):
        parse_listing(html)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("120,11", "120.11"), ("1.442", "1442"), ("1.442,5", "1442.5"), ("120.5", "120.5")],
)
def test_reads_numbers_with_decimal_comma_or_point(value, expected):
    page = listing_page(attributes={"ESTATE_SIZE/LIVING_AREA": value})

    assert parse_listing(page).living_area == Decimal(expected)
