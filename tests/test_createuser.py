import pytest
from django.core.management import CommandError, call_command

pytestmark = pytest.mark.django_db


def log_in(client, name, password):
    return client.post("/login/", {"username": name, "password": password})


def test_created_user_can_log_in(client, monkeypatch):
    monkeypatch.setenv("NESTLOG_PASSWORD", "correct horse")

    call_command("createuser", "alex")

    assert log_in(client, "alex", "correct horse").status_code == 302
    assert client.get("/").status_code == 200


def test_existing_name_is_refused_and_keeps_the_old_password(client, monkeypatch):
    monkeypatch.setenv("NESTLOG_PASSWORD", "first")
    call_command("createuser", "alex")
    monkeypatch.setenv("NESTLOG_PASSWORD", "second")

    with pytest.raises(CommandError, match="alex already exists"):
        call_command("createuser", "alex")

    assert log_in(client, "alex", "first").status_code == 302


def test_created_user_can_use_the_admin(client, monkeypatch):
    monkeypatch.setenv("NESTLOG_PASSWORD", "correct horse")
    call_command("createuser", "alex")
    log_in(client, "alex", "correct horse")

    assert client.get("/admin/").status_code == 200
