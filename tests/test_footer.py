"""The footer: how far the search has come, the love line, the version and whom to tell."""

import re

import pytest

from nestlog.core.models import House

pytestmark = pytest.mark.django_db


def footer(client, path="/"):
    page = client.get(path).text
    found = re.search(r"<footer.*?</footer>", page, re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", found.group(0)).split()) if found else ""


def test_counts_the_houses_looked_at(alex):
    for n in range(3):
        House.objects.create(title=f"Haus {n}", status="rejected" if n == 0 else "watching")

    assert "3 houses looked at, 1 nest to find" in footer(alex)


def test_one_house(alex):
    House.objects.create(title="Haus")

    assert "1 house looked at" in footer(alex)


def test_a_bought_house_is_the_nest_found(alex):
    House.objects.create(title="Haus", status=House.Status.BOUGHT)

    assert "nest found" in footer(alex)
    assert "nest to find" not in footer(alex)


def test_love_line_and_version(alex, settings):
    settings.NESTLOG_VERSION = "9.9.9"

    text = footer(alex)
    assert "made with ♥ by a husband, for his wife" in text
    assert "nestlog 9.9.9" in text


def test_contact_from_the_settings(alex, settings):
    settings.CONTACT = "Alex, 0664 1234567"

    assert "Something broken? Alex, 0664 1234567" in footer(alex)


def test_an_email_contact_is_a_mail_link(alex, settings):
    settings.CONTACT = "alex@example.org"

    page = alex.get("/").text
    assert 'href="mailto:alex@example.org"' in page


def test_no_contact_no_question(alex, settings):
    settings.CONTACT = ""

    assert "Something broken?" not in footer(alex)


def test_on_every_page(alex):
    assert "nestlog" in footer(alex, "/activity/")
    assert "nestlog" in footer(alex, "/manage/")


def test_not_before_login(client, settings):
    settings.CONTACT = "alex@example.org"

    assert footer(client, "/login/") == ""
