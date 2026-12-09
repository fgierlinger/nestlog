"""A dot on each house in the list with something new to you since you last opened it."""

import re

import pytest

from nestlog.core.models import House, HouseVisit, PricePoint, StatusChange, Vote

pytestmark = pytest.mark.django_db


def dotted(client, view="list") -> set[str]:
    """The titles of the houses that carry a dot."""
    page = client.get(f"/?view={view}").text
    links = re.findall(
        r'<a class="(?:house-row|card)[^"]*" href="/houses/(\d+)/">(.*?)</a>', page, re.S
    )
    return {House.objects.get(pk=pk).title for pk, html in links if 'class="unread-dot"' in html}


@pytest.fixture
def sam_user(sam, django_user_model):
    return django_user_model.objects.get(username="sam")


@pytest.fixture
def seen(alex):
    """Two houses alex has opened."""
    leni = House.objects.create(title="Haus Leni")
    wald = House.objects.create(title="Waldhaus")
    alex.get(f"/houses/{leni.pk}/")
    alex.get(f"/houses/{wald.pk}/")
    return leni, wald


def test_nothing_new_no_dot(alex, seen):
    assert dotted(alex) == set()


def test_what_the_other_one_did_gets_a_dot(alex, seen, sam_user):
    leni, _ = seen
    Vote.objects.create(house=leni, user=sam_user, value="up", status=leni.status)

    assert dotted(alex) == {"Haus Leni"}
    assert dotted(alex, "board") == {"Haus Leni"}


def test_what_nestlog_did_gets_a_dot(alex, seen):
    _, wald = seen
    wald.prices.create(date=wald.created_at.date(), price=400000, source=PricePoint.Source.FETCHER)
    StatusChange.objects.create(house=wald, from_status="watching", to_status="inquired")

    assert dotted(alex) == {"Waldhaus"}


def test_your_own_actions_get_no_dot(alex, seen, user):
    leni, _ = seen
    Vote.objects.create(house=leni, user=user, value="up", status=leni.status)

    assert dotted(alex) == set()


def test_opening_the_house_clears_its_dot(alex, seen, sam_user):
    leni, _ = seen
    Vote.objects.create(house=leni, user=sam_user, value="up", status=leni.status)

    alex.get(f"/houses/{leni.pk}/")

    assert dotted(alex) == set()


def test_each_person_has_their_own_dots(alex, sam, seen, user):
    leni, _ = seen
    Vote.objects.create(house=leni, user=user, value="up", status=leni.status)

    assert dotted(alex) == set()
    assert "Haus Leni" in dotted(sam)


def test_a_house_the_other_one_added_gets_a_dot(alex, sam):
    sam.post("/houses/new/", {"title": "Haus am See", "status": "watching"})

    assert dotted(alex) == {"Haus am See"}
    assert dotted(sam) == set()  # sam added it


def test_a_rejected_house_keeps_its_dot(alex, seen, sam_user):
    leni, _ = seen
    leni.status = House.Status.REJECTED
    leni.save()
    Vote.objects.create(house=leni, user=sam_user, value="down", status=leni.status)

    assert dotted(alex) == {"Haus Leni"}


def test_the_dot_says_how_much_is_new(alex, seen, sam_user):
    leni, _ = seen
    Vote.objects.create(house=leni, user=sam_user, value="up", status=leni.status)
    Vote.objects.create(house=leni, user=sam_user, value="down", status=leni.status)

    assert 'title="2 new"' in alex.get("/").text


def test_a_visit_is_kept_per_person_and_house(alex, seen):
    leni, _ = seen
    alex.get(f"/houses/{leni.pk}/")

    assert HouseVisit.objects.filter(house=leni).count() == 1
