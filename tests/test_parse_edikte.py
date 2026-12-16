"""Reading the Ediktsdatei: the search result and one edict's page."""

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from nestlog.core import edikte
from tests.edikte_pages import edict_page, search_page

VIENNA = ZoneInfo("Europe/Vienna")
ID = "0123456789abcdef0123456789abcdef"


def test_the_search_covers_all_of_austria_and_the_property_kinds():
    url = edikte.search_url()

    assert url.startswith("https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/suchedi?SearchView")
    assert "%5BVKat%5D%3D%28EH%29" in url and "%5BVKat%5D%3D%28GW%29" in url
    assert "BL" not in url


def test_search_rows():
    page = search_page(
        (
            ID,
            "Versteigerung (14.01.2027)",
            "9999 Beispielsdorf Wiesenweg 7",
            "Einfamilienhaus",
            "Haus mit Garten",
        ),
        ("f" * 32, "Zuschlag ohne Überbot", "1010 Wien Ring 1", "Eigentumswohnung", "W 12"),
        (
            "e" * 32,
            "Verschiebung (von 19.11.2026 auf 14.01.2027)",
            "3340 Ort Gasse 6",
            "Zweifamilienhaus",
            "Exekutionssache",
        ),
    )

    rows = edikte.parse_search(page.decode())

    assert [(r.edict_id, r.kind) for r in rows] == [
        (ID, "Versteigerung"),
        ("f" * 32, "Zuschlag ohne Überbot"),
        ("e" * 32, "Verschiebung"),
    ]
    assert rows[0].upcoming and rows[2].upcoming and not rows[1].upcoming


def test_a_page_without_the_result_table_is_an_error():
    with pytest.raises(edikte.EdictParseError):
        edikte.parse_search("<html>Wartungsarbeiten</html>")


def test_an_edict():
    edict = edikte.parse_edict(edict_page().decode(), ID)

    assert edict.edict_id == ID
    assert edict.kind == "Versteigerung"
    assert edict.title == "Einfamilienhaus mit Garten"
    assert edict.court == "BG Beispielstadt"
    assert edict.case_number == "12 E 34/26k"
    assert edict.changed_on == dt.date(2026, 12, 10)
    assert edict.auction_at == dt.datetime(2027, 1, 14, 9, 30, tzinfo=VIENNA)
    assert edict.place == "Bezirksgericht Beispielstadt, Saal 3"
    assert edict.register_key == "99001/123"
    assert edict.street == "Wiesenweg 7"
    assert (edict.post_code, edict.town) == ("9999", "Beispielsdorf")
    assert edict.category == "Einfamilienhaus"
    assert edict.description.startswith("Einfamilienhaus mit Keller")
    assert edict.plot_area == Decimal("812")
    assert edict.living_area == Decimal("142.50")
    assert edict.estimate == 320000
    assert edict.minimum_bid == 160000
    files = "https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/0"
    assert edict.files == [
        ("Langgutachten", "Gutachten Wiesenweg.pdf", f"{files}/a1/$file/Gutachten%20Wiesenweg.pdf"),
        ("Grundriss", "Grundriss EG.jpg", f"{files}/b1/$file/Grundriss%20EG.jpg"),
    ]
    assert edict.photo_urls == [f"{files}/c1/$file/IMG_0001.JPG", f"{files}/c2/$file/IMG_0002.JPG"]
    assert edict.url == f"https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/alldoc/{ID}!OpenDocument"


def test_a_postponed_auction_has_its_new_date():
    page = edict_page(
        kind="Verschiebung", when="am 04.02.2027 um 10:00 Uhr", former="am 19.11.2026 um 10:00 Uhr"
    )

    edict = edikte.parse_edict(page.decode(), ID)

    assert edict.kind == "Verschiebung"
    assert edict.auction_at == dt.datetime(2027, 2, 4, 10, 0, tzinfo=VIENNA)


def test_a_flat_is_told_apart_by_its_share():
    edict = edikte.parse_edict(edict_page(blnr="17").decode(), ID)

    assert edict.register_key == "99001/123/17"


def test_missing_values_are_none():
    page = edict_page(plot="", size="", estimate="", minimum="", reports=(), plans=(), photos=())

    edict = edikte.parse_edict(page.decode(), ID)

    assert (edict.plot_area, edict.living_area, edict.estimate, edict.minimum_bid) == (
        None,
        None,
        None,
        None,
    )
    assert edict.files == [] and edict.photo_urls == []


def test_an_edict_page_without_a_register_entry_is_an_error():
    with pytest.raises(edikte.EdictParseError):
        edikte.parse_edict("<html><body>Dokument nicht gefunden</body></html>", ID)


def test_a_sale_names_the_property_and_the_winning_bid():
    from tests.edikte_pages import sale_page

    edict = edikte.parse_edict(sale_page(blnr="22").decode(), ID)

    assert edict.kind == "Zuschlag ohne Überbot"
    assert edict.register_key == "99001/123/22"
    assert edict.sale_price == 330000
    assert edict.changed_on == dt.date(2036, 1, 20)


def test_dates_without_leading_zeros():
    edict = edikte.parse_edict(edict_page(when="am 8.1.2027 um 8:30 Uhr").decode(), ID)

    assert edict.auction_at == dt.datetime(2027, 1, 8, 8, 30, tzinfo=VIENNA)
