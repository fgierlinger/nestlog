"""The Maklers tab: every makler's people with the houses they offer, so a caller is
found in a moment, by name, company, mail or a few digits of the phone number."""

import re

import pytest

from nestlog.core import maklers
from nestlog.core.models import House

pytestmark = pytest.mark.django_db


def house(title, company="", person="", phone="", email="", status=House.Status.INQUIRED):
    return House.objects.create(
        title=title,
        status=status,
        contact_company=company,
        contact_person=person,
        contact_phone=phone,
        contact_email=email,
    )


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def tab(client, query=""):
    page = client.get(f"/maklers/{query}").text
    start = page.index('id="maklers"')
    return page[start : page.index("</main>", start)]


# Grouping


def test_houses_are_grouped_by_company_then_person():
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster", "+43 664 1234567")
    house("Villa Sonne", "beispiel immobilien gmbh ", "Anna Muster")
    house("Wohnung Top 3", "Beispiel Immobilien GmbH", "Bernd Probe")
    house("Bauernhaus", "Andere Makler KG", "Carla Test")

    companies = maklers.directory()

    assert [c.name for c in companies] == ["Andere Makler KG", "Beispiel Immobilien GmbH"]
    people = companies[1].people
    assert [p.name for p in people] == ["Anna Muster", "Bernd Probe"]
    assert [h.title for h in people[0].houses] == ["Haus am Bach", "Villa Sonne"]
    assert people[0].phones == ["+43 664 1234567"]


def test_without_a_company_the_person_stands_alone_at_the_end():
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster")
    house("Privathaus", "", "Dora Privat", "0676 555 44 33")

    companies = maklers.directory()

    assert [c.name for c in companies] == ["Beispiel Immobilien GmbH", ""]
    assert companies[1].people[0].name == "Dora Privat"


def test_a_person_without_a_name_is_known_by_mail_or_phone():
    house("Haus am Bach", "Beispiel Immobilien GmbH", "", "", "office@beispiel.example")

    person = maklers.directory()[0].people[0]

    assert person.name == "" and person.emails == ["office@beispiel.example"]


def test_houses_without_any_makler_are_left_out():
    house("Selbst gefunden")

    assert maklers.directory() == []


def test_rejected_houses_are_kept_apart():
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster")
    house("Altes Haus", "Beispiel Immobilien GmbH", "Anna Muster", status=House.Status.REJECTED)

    person = maklers.directory()[0].people[0]

    assert [h.title for h in person.houses] == ["Haus am Bach"]
    assert [h.title for h in person.rejected] == ["Altes Haus"]


def test_companies_with_only_rejected_houses_come_last():
    house("Altes Haus", "Alpha Immobilien", "Anna Muster", status=House.Status.REJECTED)
    house("Haus am Bach", "Zeta Immobilien", "Zoe Probe")

    assert [c.name for c in maklers.directory()] == ["Zeta Immobilien", "Alpha Immobilien"]


# Search


@pytest.mark.parametrize(
    "query", ["4567", "0664 1234567", "+43664/1234567", "00436641234567", "664-123"]
)
def test_a_phone_number_is_found_however_it_is_written(query):
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster", "+43 664 1234567")
    house("Bauernhaus", "Andere Makler KG", "Carla Test", "0699 9876543")

    found = maklers.directory(query)

    assert [p.name for c in found for p in c.people] == ["Anna Muster"]


@pytest.mark.parametrize("query", ["anna", "MUSTER", "beispiel.example"])
def test_a_person_is_found_by_name_or_mail(query):
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster", "", "anna@beispiel.example")
    house("Wohnung Top 3", "Beispiel Immobilien GmbH", "Bernd Probe")

    found = maklers.directory(query)

    assert [p.name for c in found for p in c.people] == ["Anna Muster"]


def test_a_company_match_shows_all_its_people():
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster")
    house("Wohnung Top 3", "Beispiel Immobilien GmbH", "Bernd Probe")

    found = maklers.directory("beispiel immo")

    assert [p.name for p in found[0].people] == ["Anna Muster", "Bernd Probe"]


# The tab


def test_the_tab_lists_people_with_their_houses_and_links(alex):
    leni = house(
        "Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster", "+43 664 1234567", "a@b.example"
    )

    html = tab(alex)

    assert "Beispiel Immobilien GmbH" in html and "Anna Muster" in html
    assert 'href="tel:+436641234567"' in html
    assert 'href="mailto:a@b.example"' in html
    assert f'href="/houses/{leni.pk}/"' in html
    assert "Inquired" in text(html)


def test_the_tab_keeps_rejected_houses_folded(alex):
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster")
    house("Altes Haus", "Beispiel Immobilien GmbH", "Anna Muster", status=House.Status.REJECTED)

    html = tab(alex)

    folded = html[html.index("<details") :]
    assert "Rejected (1)" in folded and "Altes Haus" in folded


def test_the_tab_searches(alex):
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster", "+43 664 1234567")
    house("Bauernhaus", "Andere Makler KG", "Carla Test")

    html = tab(alex, "?q=1234567")

    assert "Anna Muster" in html and "Carla Test" not in html
    assert 'value="1234567"' in html


def test_nothing_found_says_so(alex):
    house("Haus am Bach", "Beispiel Immobilien GmbH", "Anna Muster")

    assert "No makler matches “Zorro”" in text(tab(alex, "?q=Zorro"))


def test_the_nav_has_maklers_after_houses(alex):
    nav = alex.get("/").text
    nav = nav[nav.index('class="topnav"') :]

    assert nav.index(">Houses<") < nav.index(">Maklers<") < nav.index(">Activity")


def test_the_tab_needs_a_login(client):
    assert client.get("/maklers/")["Location"].startswith("/login/")
