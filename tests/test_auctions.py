"""The Auctions tab: upcoming court auctions of houses and flats from the Ediktsdatei."""

import datetime as dt
import io
import re
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from PIL import Image

from nestlog.core import edikte as site
from nestlog.core.auctions import check_auctions
from nestlog.core.models import Auction
from tests.edikte_pages import edict_page, search_page

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")
TODAY = dt.date(2026, 12, 16)
HOUSE, FLAT, SOLD, MOVED = "a" * 32, "b" * 32, "c" * 32, "d" * 32
WHEN = "am 14.01.2036 um 09:30 Uhr"  # far enough ahead to stay upcoming
FILES = "https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/0"


def jpeg(size=(3000, 2000)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "green").save(buffer, "JPEG")
    return buffer.getvalue()


def row(edict, text="Versteigerung (14.01.2027)", label="Haus mit Garten"):
    return (edict, text, "9999 Beispielsdorf Wiesenweg 7", "Einfamilienhaus", label)


@pytest.fixture
def court(edikte):
    """The site with one house and one flat up for auction, and one sold flat."""
    edikte[site.search_url()] = (
        200,
        search_page(
            row(HOUSE), row(FLAT, label="Wohnung Top 3"), row(SOLD, "Zuschlag mit Überbot")
        ),
    )
    edikte[site.edict_url(HOUSE)] = (200, edict_page(when=WHEN))
    edikte[site.edict_url(FLAT)] = (
        200,
        edict_page(
            label="Wohnung Top 3",
            blnr="5",
            category="Eigentumswohnung",
            when="am 20.01.2036 um 10:00 Uhr",
            photos=(),
            estimate="190.000,00&nbsp;EUR",
            minimum="95.000,00&nbsp;EUR",
        ),
    )
    edikte[f"{FILES}/c1/$file/IMG_0001.JPG"] = (200, jpeg())
    return edikte


def test_each_upcoming_auction_is_read_once(court):
    check_auctions(TODAY)

    house = Auction.objects.get(register_key="99001/123")
    assert house.title == "Einfamilienhaus mit Garten"
    assert house.edict_id == HOUSE
    assert house.auction_at == dt.datetime(2036, 1, 14, 9, 30, tzinfo=VIENNA)
    assert (house.estimate, house.minimum_bid) == (320000, 160000)
    assert house.address == "Wiesenweg 7, 9999 Beispielsdorf"
    assert Auction.objects.count() == 2  # not the sold one
    assert site.edict_url(SOLD) not in court.requests

    court.requests.clear()
    check_auctions(TODAY + dt.timedelta(days=1))
    assert court.requests == [site.search_url()]


def test_the_first_photo_is_kept_small(court):
    check_auctions(TODAY)

    photo = Auction.objects.get(edict_id=HOUSE).photo
    with photo.open("rb") as file:
        assert max(Image.open(file).size) == 1600
    assert f"{FILES}/c2/$file/IMG_0002.JPG" not in court.requests


@pytest.mark.parametrize("label", ["Exekutionssache Maria Muster", "EZ 235 KG 23012", "Objekt 1"])
def test_a_useless_label_gives_way_to_category_and_town(court, label):
    court[site.search_url()] = (200, search_page(row(HOUSE)))
    court[site.edict_url(HOUSE)] = (
        200,
        edict_page(label="Exekutionssache Maria Muster", when=WHEN),
    )

    check_auctions(TODAY)

    assert Auction.objects.get().title == "Einfamilienhaus in Beispielsdorf"


def test_a_postponement_moves_the_known_auction(court):
    check_auctions(TODAY)
    court[site.search_url()] = (
        200,
        search_page(row(HOUSE), row(MOVED, "Verschiebung (von 14.01.2027 auf 04.02.2027)")),
    )
    court[site.edict_url(MOVED)] = (
        200,
        edict_page(
            kind="Verschiebung",
            changed="17.12.2026",
            when="am 04.02.2036 um 10:00 Uhr",
            former=WHEN,
        ),
    )

    check_auctions(TODAY + dt.timedelta(days=1))

    house = Auction.objects.get(register_key="99001/123")
    assert house.auction_at == dt.datetime(2036, 2, 4, 10, 0, tzinfo=VIENNA)
    assert house.edict_id == MOVED
    assert Auction.objects.count() == 2


def test_an_auction_no_longer_listed_is_marked(court):
    check_auctions(TODAY)
    court[site.search_url()] = (200, search_page(row(HOUSE)))

    check_auctions(TODAY + dt.timedelta(days=1))

    assert not Auction.objects.get(edict_id=FLAT).listed
    assert Auction.objects.get(edict_id=HOUSE).listed


def test_an_unreadable_search_keeps_what_is_known_and_fails_the_job(court):
    check_auctions(TODAY)
    court[site.search_url()] = (503, b"Wartung")

    with pytest.raises(site.EdictParseError):
        check_auctions(TODAY + dt.timedelta(days=1))

    assert Auction.objects.filter(listed=True).count() == 2


def test_an_unreadable_edict_is_tried_again_next_time(court):
    court[site.edict_url(FLAT)] = (500, b"Fehler")
    check_auctions(TODAY)
    assert Auction.objects.count() == 1

    court[site.edict_url(FLAT)] = (200, edict_page(blnr="5", photos=(), when=WHEN))
    check_auctions(TODAY + dt.timedelta(days=1))
    assert Auction.objects.count() == 2


# The tab


def tab(client, query=""):
    page = client.get(f"/auctions/{query}").text
    start = page.index('id="auctions"')
    return page[start : page.index("</main>", start)]


def test_the_tab_lists_upcoming_auctions_soonest_first(alex, court):
    check_auctions(TODAY)

    html = tab(alex, "?show=all")

    assert html.index("Einfamilienhaus mit Garten") < html.index("Wohnung Top 3")
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "14.01.2036 09:30" in text
    assert "9999 Beispielsdorf" in text
    assert "Schätzwert € 320.000" in text
    assert "Geringstes Gebot € 160.000" in text
    assert "142,5 m²" in text and "812 m² plot" in text
    assert f'href="{site.edict_url(HOUSE)}"' in html


def test_the_tab_shows_the_photo(alex, court):
    check_auctions(TODAY)
    house = Auction.objects.get(edict_id=HOUSE)

    assert f'src="/auctions/{house.pk}/photo/' in tab(alex, "?show=all")
    assert alex.get(f"/auctions/{house.pk}/photo/").status_code == 200


def test_past_and_unlisted_auctions_leave_the_tab(alex, court):
    check_auctions(TODAY)
    Auction.objects.filter(edict_id=HOUSE).update(auction_at=timezone.now() - dt.timedelta(hours=1))
    Auction.objects.filter(edict_id=FLAT).update(listed=False)

    html = tab(alex, "?show=all")

    assert "Einfamilienhaus mit Garten" not in html and "Wohnung Top 3" not in html


def test_the_nav_has_the_tab_after_activity(alex):
    nav = alex.get("/").text
    assert nav.index(">Activity") < nav.index(">Auctions") < nav.index(">Inbox")
