"""The makler's contact on each house: company, person, phone, mail.

Who wins, as with the key facts: your value > listing > mail > analysis.
"""

import re

import pytest

from nestlog.core.analysis import analyse_house
from nestlog.core.listing_check import check_listings
from nestlog.core.mail import fetch_mails
from nestlog.core.matching import assign
from nestlog.core.models import House, Mail
from tests.mail_samples import INQUIRY_ADDRESS, FakeMailbox, makler_reply, willhaben_copy
from tests.test_check_listings import DAY1, listing, watched_house  # noqa: F401
from tests.test_facts_from_documents import EXPOSE, NOTHING, fact
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

CONTACT = {
    "CONTACT/COMPANYNAME": "Musterhaus Immobilien GmbH",
    "CONTACT/NAME": "Erika Musterfrau",
    "CONTACT/PHONE": "00436641234567",
}


@pytest.fixture
def house():
    return House.objects.create(title="Einfamilienhaus Leni", status=House.Status.INQUIRED)


def received(raw):
    box = FakeMailbox()
    box.add(raw)
    fetch_mails(box)
    return Mail.objects.order_by("-id").first()


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def contact_panel(client, house):
    page = client.get(f"/houses/{house.pk}/").text
    start = page.index('id="contact"')
    return page[start : page.index("</section>", start)]


def analysed(house, analyst, **found):
    facts = {**NOTHING, **{f"contact_{k}": fact(v) for k, v in found.items()}}
    analyst.reply = {**analyst.reply, "facts": facts, "address": {"found_in": "", "address": ""}}
    analyse_house(house)
    house.refresh_from_db()


# S1: the listing


def test_the_listing_fills_company_person_and_phone(alex, willhaben):
    willhaben[URL] = (200, listing_page(attributes=CONTACT, photos=[]).encode())
    watched_house(alex)
    check_listings(DAY1)

    house = House.objects.get()
    assert house.contact_company == "Musterhaus Immobilien GmbH"
    assert house.contact_person == "Erika Musterfrau"
    assert house.contact_phone == "+43 6641234567"


def test_the_listing_keeps_your_values(alex, willhaben):
    willhaben[URL] = (200, listing_page(attributes=CONTACT, photos=[]).encode())
    url = watched_house(alex)
    alex.post(f"{url}edit/", {"title": "Haus am Bach", "contact_person": "Herr Huber"})

    check_listings(DAY1)

    assert House.objects.get().contact_person == "Herr Huber"


# S2: mails


def test_a_makler_mail_fills_mail_address_person_and_company(house, settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    mail = received(makler_reply(attachments=()))

    assign(mail, house, Mail.Match.HAND)

    house.refresh_from_db()
    assert house.contact_email == "muster@immo.example"
    assert house.contact_person == "Maria Muster"
    assert house.contact_company == "Muster Immobilien"


def test_a_mail_does_not_replace_the_listing(alex, willhaben, settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    willhaben[URL] = (200, listing_page(attributes=CONTACT, photos=[]).encode())
    watched_house(alex)
    check_listings(DAY1)
    house = House.objects.get()

    assign(received(makler_reply(attachments=())), house, Mail.Match.HAND)

    house.refresh_from_db()
    assert house.contact_person == "Erika Musterfrau"
    assert house.contact_email == "muster@immo.example"  # the listing had none


def test_willhabens_copy_and_our_own_mails_are_ignored(house, settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]

    assign(received(willhaben_copy()), house, Mail.Match.HAND)
    ours = makler_reply(sender=f"Alex <{INQUIRY_ADDRESS}>", message_id="<o@x>", attachments=())
    assign(received(ours), house, Mail.Match.HAND)

    house.refresh_from_db()
    assert (house.contact_email, house.contact_person) == ("", "")


# S3: the analysis


def test_the_analysis_fills_the_missing_phone(house, analyst):
    house.contact_person = "Erika Musterfrau"
    house.save()

    analysed(house, analyst, phone="+43 676 1234567", person="Sanela Hodzic")

    assert house.contact_phone == "+43 676 1234567"
    assert house.contact_person == "Erika Musterfrau"  # known before: stays


def test_the_analysis_leaves_your_values(alex, house, analyst):
    alex.post(f"/houses/{house.pk}/edit/", {"title": house.title, "contact_phone": "0664 111"})

    analysed(house, analyst, phone="+43 676 1234567")

    assert house.contact_phone == "0664 111"


# S4: the panel and Edit


def test_the_panel_links_phone_and_mail_and_names_sources(alex, house, analyst, settings):
    settings.INQUIRY_ADDRESSES = [INQUIRY_ADDRESS]
    assign(received(makler_reply(attachments=())), house, Mail.Match.HAND)
    analysed(house, analyst, phone="+43 676 1234567")

    panel = contact_panel(alex, house)

    assert 'href="tel:+436761234567"' in panel
    assert 'href="mailto:muster@immo.example"' in panel
    assert f"+43 676 1234567 ✦ from {EXPOSE}" in text(panel)
    assert "Maria Muster from the mail of 26.11.2026" in text(panel)


def test_edit_marks_contact_as_yours(alex, house):
    alex.post(f"/houses/{house.pk}/edit/", {"title": house.title, "contact_company": "Huber KG"})

    assert "Huber KG set by alex" in text(contact_panel(alex, house))


def test_no_contact_yet_links_to_edit(alex, house):
    panel = contact_panel(alex, house)

    assert "No contact yet" in panel
    assert f'href="/houses/{house.pk}/edit/#contact"' in panel
