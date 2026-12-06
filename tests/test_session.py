import pytest

pytestmark = pytest.mark.django_db

NINETY_DAYS = 90 * 24 * 60 * 60


@pytest.fixture
def logged_in(client, django_user_model):
    django_user_model.objects.create_user("alex", password="correct horse")
    response = client.post("/login/", {"username": "alex", "password": "correct horse"})
    return client, response


def test_login_keeps_you_logged_in_for_at_least_ninety_days(logged_in):
    _, response = logged_in

    assert response.cookies["sessionid"]["max-age"] >= NINETY_DAYS


def test_every_visit_renews_the_session(logged_in):
    client, _ = logged_in

    response = client.get("/")

    assert "sessionid" in response.cookies
    assert response.cookies["sessionid"]["max-age"] >= NINETY_DAYS
