import pytest

from nestlog.core.mail import fetch_mails
from nestlog.core.models import House, Mail
from tests.mail_samples import FakeMailbox, makler_reply, willhaben_copy
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db

BY_CODE = "https://www.willhaben.at/iad/object?adId=1234567890"


def receive(raw):
    mailbox = FakeMailbox()
    mailbox.add(raw)
    fetch_mails(mailbox)
    return Mail.objects.get()


def create(client, mail):
    return client.post(f"/mails/{mail.pk}/house/")


@pytest.fixture
def listing(willhaben):
    willhaben[BY_CODE] = (200, listing_page(photos=[]).encode())
    willhaben[URL] = (200, listing_page(photos=[]).encode())
    return willhaben


def test_the_inbox_offers_a_new_house_for_each_mail(alex):
    receive(makler_reply())

    assert "New house from this mail" in alex.get("/inbox/").text


def test_a_willhaben_copy_creates_the_house_from_its_listing(alex, listing):
    mail = receive(willhaben_copy(code="1234567890"))

    response = create(alex, mail)

    house = House.objects.get()
    assert response["Location"] == f"/houses/{house.pk}/"
    assert listing.requests == [BY_CODE]
    assert house.title == "Haus mit Garten in Beispielsdorf"
    assert house.status == House.Status.INQUIRED
    assert house.current_price == 554000
    assert house.listings.get().willhaben_id == "1234567890"
    mail.refresh_from_db()
    assert mail.house == house
    assert "No mails waiting." in alex.get("/inbox/").text


def test_a_listing_no_longer_online_still_makes_the_house_from_the_mail(alex, willhaben):
    willhaben[BY_CODE] = (404, b"gone")
    mail = receive(willhaben_copy(code="1234567890"))

    create(alex, mail)

    house = House.objects.get()
    assert house.title == "Haus mit Garten in Beispielsdorf"
    assert house.address == "2511 Beispielsdorf"
    assert house.current_price == 554000
    assert house.listings.get().offline_since is not None


def test_a_listing_already_in_nestlog_gets_the_mail_instead_of_a_second_house(alex, listing):
    alex.post("/houses/new/link/", {"url": URL})
    known = House.objects.get()
    mail = receive(willhaben_copy(code="1234567890"))

    response = create(alex, mail)

    assert response["Location"] == f"/houses/{known.pk}/"
    assert House.objects.count() == 1
    mail.refresh_from_db()
    assert mail.house == known
    assert "This listing is already in nestlog." in alex.get(response["Location"]).text


@pytest.mark.parametrize(
    ("subject", "title"),
    [
        ("Exposé - Einfamilienhaus Leni", "Einfamilienhaus Leni"),
        ('Anfrage zum Objekt  "Bungalow mit Pool"', "Bungalow mit Pool"),
        ("Anfrage zu Bungalow mit Pool (no-reply@willhaben.at)", "Bungalow mit Pool"),
        (
            "AW: Re: Stilvolle Dachgeschosswohnung mit Garten",
            "Stilvolle Dachgeschosswohnung mit Garten",
        ),
        ("", "House from mail"),
    ],
)
def test_a_mail_without_listing_creates_a_house_titled_from_its_subject(alex, subject, title):
    mail = receive(makler_reply(subject=subject, attachments=()))

    response = create(alex, mail)

    house = House.objects.get()
    assert response["Location"] == f"/houses/{house.pk}/edit/"
    assert house.title == title
    assert house.status == House.Status.INQUIRED
    mail.refresh_from_db()
    assert mail.house == house


def test_a_willhaben_link_in_the_text_works_like_the_code(alex, listing):
    mail = receive(makler_reply(extra=f'Inserat: <a href="{URL}">{URL}</a>'))
    assert URL in mail.text

    create(alex, mail)

    assert House.objects.get().listings.get().willhaben_id == "1234567890"
    assert listing.requests == [URL]


def test_the_edit_page_shows_the_mail_next_to_the_form(alex):
    mail = receive(makler_reply(subject="Exposé - Einfamilienhaus Leni"))

    page = alex.get(create(alex, mail)["Location"]).text

    form = page.index("<form")
    side = page.index('id="mails"')
    assert form < side
    assert "Exposé - Einfamilienhaus Leni" in page[side:]
    assert "Anbei erhalten Sie das Exposé." in page[side:]
    assert "<details open>" in page[side:]


def test_the_edit_page_has_no_mail_box_without_mails(alex):
    url = alex.post("/houses/new/", {"title": "Haus"})["Location"]

    assert 'id="mails"' not in alex.get(f"{url}edit/").text
