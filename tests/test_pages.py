import pytest

pytestmark = pytest.mark.django_db


def test_anonymous_visitor_is_sent_to_login(client):
    response = client.get("/")

    assert response.status_code == 302
    assert response["Location"] == "/login/?next=/"


def test_logged_in_user_sees_empty_house_list(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("alex", password="pw"))

    response = client.get("/")

    assert response.status_code == 200
    assert "Houses" in response.text
    assert "No houses yet" in response.text


def test_user_can_log_in_and_is_sent_back(client, django_user_model):
    django_user_model.objects.create_user("alex", password="correct horse")

    response = client.post("/login/?next=/", {"username": "alex", "password": "correct horse"})

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert client.get("/").status_code == 200


def test_wrong_password_shows_error_and_stays_logged_out(client, django_user_model):
    django_user_model.objects.create_user("alex", password="correct horse")

    response = client.post("/login/", {"username": "alex", "password": "wrong"})

    assert response.status_code == 200
    assert "Name or password is wrong" in response.text
    assert client.get("/").status_code == 302
