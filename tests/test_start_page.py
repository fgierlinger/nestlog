import pytest

from tests.test_houses import add
from tests.test_status import set_status

pytestmark = pytest.mark.django_db


def house(client, title, status=None, note="Nein"):
    url = add(client, title=title)["Location"]
    if status:
        set_status(client, url, status, note)
    return url


def section(page, start, end=None):
    i = page.index(start)
    return page[i : page.index(end, i) if end else None]


def test_rejected_houses_are_listed_separately(alex):
    house(alex, "Haus Eins")
    house(alex, "Haus Zwei", "rejected")

    page = alex.get("/").text

    assert "1 active · 1 rejected" in page
    active = section(page, '<div class="houses">', "<details")
    assert "Haus Eins" in active
    assert "Haus Zwei" not in active
    assert "Haus Zwei" in section(page, "<summary>Rejected (1)</summary>")


def test_pipeline_shows_one_column_per_status(alex):
    house(alex, "Haus Eins")
    house(alex, "Haus Zwei", "viewed")
    house(alex, "Haus Drei", "rejected")

    page = alex.get("/?view=board").text

    columns = page.split('<section class="column"')[1:]
    titles = [c[c.index("<h3><span>") + 10 : c.index("</span>")] for c in columns]
    assert titles == [
        "Watching",
        "Inquired",
        "Documents received",
        "Viewing scheduled",
        "Viewed",
        "Shortlisted",
        "Offer made",
        "Bought",
        "Rejected",
    ]
    assert "Haus Eins" in columns[0]
    assert "Haus Zwei" in columns[4]
    assert "Haus Drei" in columns[8]


def test_the_chosen_view_is_remembered(alex):
    house(alex, "Haus Eins")
    alex.get("/?view=board")

    assert '<section class="column"' in alex.get("/").text

    alex.get("/?view=list")

    assert '<section class="column"' not in alex.get("/").text
