import pytest


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user("alex", password="pw")


@pytest.fixture
def alex(client, user):
    """A client logged in as alex."""
    client.force_login(user)
    return client


@pytest.fixture
def sam(django_user_model, user):
    """A second client, logged in as sam (alex exists too)."""
    from django.test import Client

    client = Client()
    client.force_login(django_user_model.objects.create_user("sam", password="pw"))
    return client


@pytest.fixture(autouse=True)
def data_dir(settings, tmp_path):
    """Uploaded files go to a fresh directory per test."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


class FakeWillhaben(dict):
    """Maps URL → (HTTP status, body); unknown URLs answer 404.

    A body that is an Exception is raised instead, like a network error.
    Every requested URL is recorded in `requests`.
    """

    def __init__(self):
        super().__init__()
        self.requests = []

    def http_get(self, url):
        self.requests.append(url)
        status, body = self.get(url, (404, b"Not found"))
        if isinstance(body, Exception):
            raise body
        return status, body


@pytest.fixture
def willhaben(monkeypatch):
    fake = FakeWillhaben()
    monkeypatch.setattr("nestlog.core.willhaben.http_get", fake.http_get)
    return fake
