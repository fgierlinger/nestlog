"""Watch or Not for us: the couple's decision on an auction, shared between them."""

import datetime as dt
import re
from decimal import Decimal

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from nestlog.core import auctions, documents
from nestlog.core.models import Analysis, Auction, Document, House, PricePoint
from tests.test_auction_checks import auction, judge, tab  # noqa: F401
from tests.test_auctions import jpeg

pytestmark = pytest.mark.django_db

FILES = "https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/0"
REPORT = f"{FILES}/a1/$file/Gutachten%20Wiesenweg.pdf"
PLAN = f"{FILES}/b1/$file/Grundriss%20EG.jpg"
SITE = f"{FILES}/b2/$file/Lageplan.jpg"


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture
def leni():
    found = auction(
        "Haus Leni",
        verdict="+",
        files=[
            ["Langgutachten", "Gutachten Wiesenweg.pdf", REPORT],
            ["Grundriss", "Grundriss EG.jpg", PLAN],
            ["Lageplan", "Lageplan.jpg", SITE],
        ],
    )
    found.photo.save("leni.jpg", ContentFile(jpeg((40, 30))))
    return found


@pytest.fixture
def court_files(edikte):
    edikte[REPORT] = (200, b"%PDF-1.4 Gutachten")
    edikte[PLAN] = (200, jpeg((80, 60)))
    edikte[SITE] = (200, jpeg((80, 60)))
    return edikte


def watch(client, found):
    response = client.post(f"/auctions/{found.pk}/watch/")
    return House.objects.get(pk=response["Location"].split("/")[2])


# Watch


def test_watch_makes_a_house_from_the_auction(alex, leni, user):
    house = watch(alex, leni)

    assert house.title == "Haus Leni"
    assert house.status == House.Status.WATCHING
    assert house.address == "Wiesenweg 7, 9020 Klagenfurt"
    assert house.address_precision == House.Precision.EXACT
    assert (house.living_area, house.plot_area) == (Decimal("142.50"), Decimal("812.00"))
    assert house.origin == House.Origin.AUCTION
    assert house.created_by == user
    assert house.photo
    price = house.prices.get()
    assert (price.price, price.source) == (320000, PricePoint.Source.AUCTION)
    leni.refresh_from_db()
    assert (leni.decision, leni.decided_by, leni.house) == ("watch", user, house)


def test_the_house_page_shows_the_auction(alex, leni):
    house = watch(alex, leni)

    page = text(alex.get(f"/houses/{house.pk}/").text)

    when = timezone.localtime(leni.auction_at)
    assert f"Court auction {when:%d.%m.%Y %H:%M}" in page
    assert "Geringstes Gebot € 160.000" in page
    assert "BG Beispielstadt 12 E 1/26k" in page
    assert "Schätzwert" in page


def test_the_files_come_with_the_next_scheduler_round_and_start_the_analysis(
    alex, leni, court_files
):
    house = watch(alex, leni)
    assert not house.documents.exists()

    auctions.fetch_watched_files()

    kinds = dict(house.documents.values_list("name", "kind"))
    assert kinds == {
        "Gutachten Wiesenweg.pdf": Document.Kind.VALUATION_REPORT,
        "Grundriss EG.jpg": Document.Kind.FLOOR_PLAN,
        "Lageplan.jpg": Document.Kind.OTHER,
    }
    analysis = house.analyses.get()
    assert analysis.trigger == Analysis.Trigger.AUTO
    read = [r.document.name for r in documents.reading_plan(house)]
    assert read == ["Gutachten Wiesenweg.pdf", "Grundriss EG.jpg"]
    auctions.fetch_watched_files()
    assert house.documents.count() == 3  # once


def test_the_house_page_says_the_files_are_on_their_way(alex, leni, court_files):
    house = watch(alex, leni)

    page = alex.get(f"/houses/{house.pk}/").text

    assert "Fetching the court's documents" in page
    assert f'hx-get="/houses/{house.pk}/analysis/?fetching=1"' in page
    assert "Analyse now" not in page


def test_the_page_reloads_once_the_files_are_in(alex, leni, court_files):
    house = watch(alex, leni)
    panel = f"/houses/{house.pk}/analysis/?fetching=1"
    assert "HX-Refresh" not in alex.get(panel).headers

    auctions.fetch_watched_files()

    response = alex.get(panel)
    assert response.headers["HX-Refresh"] == "true"
    assert "Analysis in progress" in response.text


def test_a_file_that_cannot_be_read_is_tried_again(alex, leni, court_files):
    court_files[REPORT] = (503, b"busy")
    house = watch(alex, leni)

    auctions.fetch_watched_files()
    assert house.documents.count() == 2

    court_files[REPORT] = (200, b"%PDF-1.4 Gutachten")
    auctions.fetch_watched_files()
    assert house.documents.count() == 3


def test_the_analysis_knows_about_the_auction(alex, leni, analyst):
    from nestlog.core.analysis import collect_input

    house = watch(alex, leni)

    analysis_input, _ = collect_input(house)

    assert "## Court auction" in analysis_input.text
    assert "Geringstes Gebot (lowest accepted bid): € 160.000" in analysis_input.text


def test_watching_twice_keeps_one_house(alex, sam, leni):
    first = watch(alex, leni)
    second = sam.post(f"/auctions/{leni.pk}/watch/")

    assert House.objects.count() == 1
    assert second["Location"] == f"/houses/{first.pk}/"


# Not for us


def test_not_for_us_hides_it_and_can_be_undone(alex, leni, user):
    alex.post(f"/auctions/{leni.pk}/dismiss/")

    leni.refresh_from_db()
    assert (leni.decision, leni.decided_by) == ("dismiss", user)
    assert "Haus Leni" not in tab(alex)
    assert "Haus Leni" not in tab(alex, "?show=all")
    assert "Haus Leni" in tab(alex, "?show=dismissed")

    alex.post(f"/auctions/{leni.pk}/undo/")

    leni.refresh_from_db()
    assert leni.decision == ""
    assert "Haus Leni" in tab(alex)


def test_decided_auctions_leave_suitable_and_its_count(alex, leni):
    auction("Waldhaus", n=2, verdict="+")
    alex.post(f"/auctions/{leni.pk}/dismiss/")

    assert re.search(r'Auctions <span class="count"[^>]*>1</span>', alex.get("/").text)


def test_a_watched_auction_shows_its_house_in_all(alex, leni):
    house = watch(alex, leni)

    html = tab(alex, "?show=all")

    assert f'href="/houses/{house.pk}/"' in html
    assert "Haus Leni" not in tab(alex)


def test_decided_auctions_are_not_judged_again(alex, leni, judge, settings):  # noqa: F811
    from nestlog.core.models import SearchProfile

    leni.checks.all().delete()
    auctions.judge_auctions()
    alex.post(f"/auctions/{leni.pk}/dismiss/")
    profile = SearchProfile.load()
    profile.changed_at = timezone.now()
    profile.save()

    auctions.judge_auctions()

    assert len(judge.texts) == 1


# Activity


def test_both_decisions_show_in_activity(alex, sam, leni):
    auction("Waldhaus", n=2)
    wald = Auction.objects.get(title="Waldhaus")
    sam.post(f"/auctions/{leni.pk}/watch/")
    sam.post(f"/auctions/{wald.pk}/dismiss/")

    feed = text(alex.get("/activity/").text)

    assert "Haus Leni House added from an auction sam" in feed
    assert "Waldhaus Auction: not for us sam" in feed


def test_the_dismissal_is_new_to_the_other_one(alex, sam, leni):
    alex.get("/activity/")
    sam.post(f"/auctions/{leni.pk}/dismiss/")

    assert re.search(r'Activity <span class="count[^"]*"[^>]*>1</span>', alex.get("/").text)


def test_the_dismissal_links_to_the_auctions(alex, leni):
    alex.post(f"/auctions/{leni.pk}/dismiss/")

    assert 'href="/auctions/?show=dismissed"' in alex.get("/activity/").text


def test_past_decisions_stay_in_activity(alex, leni):
    alex.post(f"/auctions/{leni.pk}/dismiss/")
    Auction.objects.filter(pk=leni.pk).update(auction_at=timezone.now() - dt.timedelta(days=3))

    assert "Auction: not for us" in alex.get("/activity/").text
