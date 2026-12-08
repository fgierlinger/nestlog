import pytest

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "url",
    [
        "/",
        "/criteria/",
        "/manage/",
        "/inbox/",
        "/mails/1/assign/",
        "/mails/1/house/",
        "/mails/1/unassign/",
        "/houses/1/documents/",
        "/documents/1/",
        "/entries/new/",
        "/entries/1/edit/",
        "/entries/1/delete/",
        "/entries/photos/1/",
        "/houses/new/",
        "/houses/new/link/",
        "/houses/1/",
        "/houses/1/edit/",
        "/houses/1/address/",
        "/houses/1/prices/",
        "/houses/1/photo/",
        "/houses/1/status/",
        "/houses/1/reopen/",
        "/houses/1/vote/",
        "/houses/1/analyse/",
        "/houses/1/analysis/",
        "/houses/1/valuation/",
        "/houses/1/listing-photos/1/",
    ],
)
def test_every_page_needs_login(client, url):
    for response in (client.get(url), client.post(url)):
        assert response.status_code == 302
        assert response["Location"].startswith("/login/?next=")
