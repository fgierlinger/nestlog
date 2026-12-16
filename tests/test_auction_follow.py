"""A watched auction's edict is followed: a new date, a corrected edict, a sale or a
cancelled auction shows in the house's timeline and in Activity."""

import datetime as dt
import re

import pytest

from nestlog.core import auctions
from nestlog.core import edikte as site
from nestlog.core.auctions import check_auctions
from nestlog.core.models import Auction, House
from tests.edikte_pages import edict_page, sale_page, search_page
from tests.test_auctions import HOUSE, MOVED, TODAY, WHEN, row

pytestmark = pytest.mark.django_db

SOLD, OFF, OTHER = "5" * 32, "6" * 32, "7" * 32


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture
def watched(edikte, user):
    """One auction on the site, watched by alex."""
    edikte[site.search_url()] = (200, search_page(row(HOUSE)))
    edikte[site.edict_url(HOUSE)] = (200, edict_page(when=WHEN, photos=()))
    check_auctions(TODAY)
    auction = Auction.objects.get()
    auctions.watch(auction, user)
    return auction


def timeline(client, house):
    return text(client.get(f"/houses/{house.pk}/").text)


def next_day(n=1):
    return TODAY + dt.timedelta(days=n)


def test_a_postponement_shows_the_new_date(alex, edikte, watched):
    edikte[site.search_url()] = (
        200,
        search_page(row(HOUSE), row(MOVED, "Verschiebung (von 14.01.2036 auf 04.02.2036)")),
    )
    edikte[site.edict_url(MOVED)] = (
        200,
        edict_page(
            kind="Verschiebung",
            changed="17.12.2026",
            when="am 04.02.2036 um 10:00 Uhr",
            former=WHEN,
            photos=(),
        ),
    )

    check_auctions(next_day())

    house = House.objects.get()
    assert re.search(
        r"Auction moved to 04.02.2036 10:00 [\d.:, ]+ Ediktsdatei", timeline(alex, house)
    )
    assert "Court auction 04.02.2036 10:00" in timeline(alex, house)
    assert "Auction moved to 04.02.2036 10:00" in text(alex.get("/activity/").text)


def test_a_corrected_edict_is_noticed_when_its_page_is_read_again(alex, edikte, watched):
    edikte[site.edict_url(HOUSE)] = (
        200,
        edict_page(when=WHEN, changed="18.12.2026", minimum="150.000,00&nbsp;EUR", photos=()),
    )

    check_auctions(next_day())

    assert "Edict corrected" in timeline(alex, House.objects.get())
    watched.refresh_from_db()
    assert watched.minimum_bid == 150000


def test_the_edict_is_read_again_once_a_day_only_while_watched(edikte, watched):
    edikte.requests.clear()

    check_auctions(next_day())

    assert edikte.requests == [site.search_url(), site.edict_url(HOUSE)]


def test_a_sale_shows_the_winning_bid(alex, edikte, watched):
    edikte[site.search_url()] = (
        200,
        search_page(
            (SOLD, "Zuschlag ohne Überbot", "9999 Beispielsdorf Wiesenweg 7", "EFH", "Haus"),
        ),
    )
    edikte[site.edict_url(SOLD)] = (200, sale_page())

    check_auctions(next_day())

    page = timeline(alex, House.objects.get())
    assert re.search(r"Auction: sold for € 330.000 [\d.:, ]+ Ediktsdatei", page)
    assert "no longer listed" in page  # the auction panel
    assert "Auction no longer listed" not in page  # the sale says more


def test_a_cancelled_auction(alex, edikte, watched):
    edikte[site.search_url()] = (
        200,
        search_page((OFF, "Entfall des Termins", "9999 Beispielsdorf Wiesenweg 7", "EFH", "Haus")),
    )
    edikte[site.edict_url(OFF)] = (200, edict_page(kind="Entfall des Termins", when=WHEN))

    check_auctions(next_day())

    assert "Auction called off" in timeline(alex, House.objects.get())


def test_an_auction_gone_without_a_word(alex, edikte, watched):
    edikte[site.search_url()] = (200, search_page())

    check_auctions(next_day())
    check_auctions(next_day(2))

    assert timeline(alex, House.objects.get()).count("Auction no longer listed") == 1


def test_sales_elsewhere_are_not_read(edikte, watched):
    edikte[site.search_url()] = (
        200,
        search_page(
            row(HOUSE),
            (OTHER, "Zuschlag mit Überbot", "1010 Wien Ring 1", "Eigentumswohnung", "W 1"),
        ),
    )
    edikte.requests.clear()

    check_auctions(next_day())

    assert site.edict_url(OTHER) not in edikte.requests


def test_unwatched_auctions_make_no_news(alex, edikte):
    edikte[site.search_url()] = (200, search_page(row(HOUSE)))
    edikte[site.edict_url(HOUSE)] = (200, edict_page(when=WHEN, photos=()))
    check_auctions(TODAY)
    edikte[site.search_url()] = (200, search_page())

    check_auctions(next_day())

    assert "no longer listed" not in alex.get("/activity/").text
