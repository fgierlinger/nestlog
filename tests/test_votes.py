import pytest

from tests.test_status import new_house, set_status, vote

pytestmark = pytest.mark.django_db


def voter_block(page, name):
    """The part of the Decision panel that shows one person's vote."""
    start = page.index(f"<b>{name}</b>")
    return page[start : page.index('<div class="voter">', start) if name == "alex" else None]


def test_vote_is_shown_with_its_reason(alex, sam):
    house = new_house(alex)

    response = vote(alex, house, "up", "Toller Garten")

    assert response.status_code == 302
    seen_by_sam = sam.get(house).text
    assert "👍" in voter_block(seen_by_sam, "alex")
    assert "Toller Garten" in seen_by_sam
    assert "Not voted yet" in voter_block(alex.get(house).text, "sam")


def test_a_new_vote_replaces_the_old_one_and_the_timeline_keeps_both(alex):
    house = new_house(alex)
    vote(alex, house, "up", "Toller Garten")
    set_status(alex, house, "viewed")

    vote(alex, house, "down", "Feuchter Keller")

    page = alex.get(house).text
    assert 'value="down" aria-pressed="true"' in page
    assert 'value="up" aria-pressed="false"' in page
    assert page.index("alex voted 👎") < page.index("alex voted 👍")
    assert "while Viewed" in page
    assert "while Watching" in page


def test_each_person_votes_only_for_themselves(alex, sam):
    house = new_house(alex)

    vote(sam, house, "maybe")

    page = alex.get(house).text
    assert "🤔" in voter_block(page, "sam")
    assert 'aria-pressed="true"' not in page


def test_unknown_vote_is_refused(alex):
    house = new_house(alex)

    vote(alex, house, "meh")

    page = alex.get(house).text
    assert "Unknown vote." in page
    assert "voted" not in page


def test_withdrawn_thumbs_up_after_the_offer_is_pointed_out(alex, sam):
    house = new_house(alex)
    vote(alex, house, "up")
    vote(sam, house, "up")
    set_status(alex, house, "offer_made")

    vote(sam, house, "maybe", "Doch unsicher")

    page = alex.get(house).text
    assert "sam’s vote is no longer 👍." in page
    assert 'id="current-status">Offer made<' in page
