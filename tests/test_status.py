import re

import pytest

from tests.test_houses import add

pytestmark = pytest.mark.django_db


def new_house(client):
    return add(client)["Location"]


def set_status(client, house, status, note=""):
    return client.post(f"{house}status/", {"status": status, "note": note})


def vote(client, house, value, reason=""):
    return client.post(f"{house}vote/", {"value": value, "reason": reason})


def status_of(client, house):
    page = client.get(house).text
    start = page.index('id="current-status"')
    return page[page.index(">", start) + 1 : page.index("<", start + 1)]


def test_move_to_the_next_status(alex):
    house = new_house(alex)

    response = set_status(alex, house, "inquired")

    assert response.status_code == 302
    assert status_of(alex, house) == "Inquired"


def test_statuses_can_be_skipped_and_corrected(alex):
    house = new_house(alex)

    set_status(alex, house, "viewing_scheduled")
    assert status_of(alex, house) == "Viewing scheduled"

    set_status(alex, house, "inquired")
    assert status_of(alex, house) == "Inquired"


def test_history_shows_who_changed_what_and_why(alex, sam):
    house = new_house(alex)

    set_status(alex, house, "inquired", "Mail an Makler geschickt")
    set_status(sam, house, "viewed")

    page = alex.get(house).text
    assert re.search(
        r"Inquired → Viewed</b>.*?>sam<.*?Watching → Inquired</b>.*?>alex<", page, re.S
    )
    assert "Mail an Makler geschickt" in page


def test_rejecting_needs_a_reason(alex):
    house = new_house(alex)

    set_status(alex, house, "rejected")
    assert "Rejecting needs a reason." in alex.get(house).text
    assert status_of(alex, house) == "Watching"

    set_status(alex, house, "rejected", "Zu nah an der Autobahn")
    assert "Zu nah an der Autobahn" in alex.get(house).text
    assert status_of(alex, house) == "Rejected"


def test_either_person_can_reject_alone(alex, sam):
    house = new_house(alex)
    vote(alex, house, "up")

    set_status(sam, house, "rejected", "Garten zu klein")

    assert status_of(alex, house) == "Rejected"


def test_reopening_needs_a_reason_and_returns_to_the_previous_status(alex):
    house = new_house(alex)
    set_status(alex, house, "viewed")
    set_status(alex, house, "rejected", "Zu teuer")

    alex.post(f"{house}reopen/", {"note": ""})
    assert "Reopening needs a reason." in alex.get(house).text
    assert status_of(alex, house) == "Rejected"

    alex.post(f"{house}reopen/", {"note": "Preis um 40.000 gesenkt"})
    assert "Preis um 40.000 gesenkt" in alex.get(house).text
    assert status_of(alex, house) == "Viewed"


def test_a_rejected_house_changes_status_only_by_reopening(alex):
    house = new_house(alex)
    set_status(alex, house, "rejected", "Nein")

    set_status(alex, house, "viewed")

    assert "Reopen the house first." in alex.get(house).text
    assert status_of(alex, house) == "Rejected"


def test_offer_needs_a_thumbs_up_from_both(alex, sam):
    house = new_house(alex)
    set_status(alex, house, "shortlisted")
    vote(alex, house, "up")

    set_status(alex, house, "offer_made")
    assert "An offer needs 👍 from both of you." in alex.get(house).text
    assert status_of(alex, house) == "Shortlisted"

    vote(sam, house, "up")
    set_status(alex, house, "offer_made")
    assert status_of(alex, house) == "Offer made"


def test_bought_only_after_an_offer(alex, sam):
    house = new_house(alex)
    set_status(alex, house, "shortlisted")

    set_status(alex, house, "bought")
    assert "Only a house with an offer can be bought." in alex.get(house).text
    assert status_of(alex, house) == "Shortlisted"

    vote(alex, house, "up")
    vote(sam, house, "up")
    set_status(alex, house, "offer_made")
    set_status(alex, house, "bought")
    assert status_of(alex, house) == "Bought"


def test_unknown_status_is_refused(alex):
    house = new_house(alex)

    set_status(alex, house, "sold_to_aliens")

    assert status_of(alex, house) == "Watching"
