"""Slice 5d-3: a small model suggests a house for each mail nestlog could not match."""

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from nestlog.core import suggestions
from nestlog.core.llm import AnalysisError, AnalystReply
from nestlog.core.mail import fetch_mails
from nestlog.core.models import House, Mail, MailSuggestion
from tests.mail_samples import FakeMailbox, makler_reply

pytestmark = pytest.mark.django_db

NOW = dt.datetime(2026, 11, 27, 9, 0, tzinfo=ZoneInfo("Europe/Vienna"))


class FakeSuggester:
    model = "claude-haiku-5-5"

    def __init__(self):
        self.prompts = []
        self.answer = {}
        self.error = None

    def suggest(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return AnalystReply(
            data=self.answer, model=self.model, usage={"input_tokens": 3000, "output_tokens": 80}
        )


@pytest.fixture
def suggester(monkeypatch):
    fake = FakeSuggester()
    monkeypatch.setattr("nestlog.core.suggestions.get_suggester", lambda: fake)
    return fake


@pytest.fixture
def houses():
    leni = House.objects.create(title="Einfamilienhaus Leni", address="Wiesengasse 16, Klagenfurt")
    House.objects.create(title="Bungalow mit Pool")
    House.objects.create(title="Altes Bauernhaus", status=House.Status.REJECTED)
    return leni


def waiting(subject="Unterlagen", extra="Das Haus in der Wiesengasse."):
    mailbox = FakeMailbox()
    mailbox.add(makler_reply(subject=subject, extra=extra, attachments=()))
    fetch_mails(mailbox)
    return Mail.objects.get()


def test_a_waiting_mail_gets_one_suggestion(suggester, houses):
    mail = waiting()
    suggester.answer = {"house_id": houses.pk, "reason": "nennt die Wiesengasse"}

    suggestions.suggest_waiting()
    suggestions.suggest_waiting()  # asked once

    assert len(suggester.prompts) == 1
    suggestion = mail.suggestion
    assert suggestion.house == houses and suggestion.reason == "nennt die Wiesengasse"
    assert suggestion.cost_usd == Decimal("0.0003")  # Haiku 5.5: 3000 × $0.10 + 80 × $0.50
    mail.refresh_from_db()
    assert mail.house is None  # never applied by itself


def test_the_model_sees_the_mail_and_the_active_houses(suggester, houses):
    waiting()

    suggestions.suggest_waiting()

    prompt = suggester.prompts[0]
    assert "Das Haus in der Wiesengasse." in prompt
    assert f"{houses.pk}: Einfamilienhaus Leni · Wiesengasse 16, Klagenfurt" in prompt
    assert "Bungalow mit Pool" in prompt
    assert "Altes Bauernhaus" not in prompt  # rejected


def test_the_inbox_shows_the_suggestion_with_assign(alex, suggester, houses):
    mail = waiting()
    suggester.answer = {"house_id": houses.pk, "reason": "nennt die Wiesengasse"}
    suggestions.suggest_waiting()

    page = alex.get("/inbox/").text

    assert "Suggestion: <b>Einfamilienhaus Leni</b> (nennt die Wiesengasse)" in page
    alex.post(f"/mails/{mail.pk}/assign/", {"house": houses.pk})
    mail.refresh_from_db()
    assert mail.house == houses and mail.matched_by == Mail.Match.HAND


@pytest.mark.parametrize("house_id", [None, 99999])
def test_no_or_an_unknown_house_shows_nothing(alex, suggester, houses, house_id):
    waiting()
    suggester.answer = {"house_id": house_id, "reason": "unklar"}

    suggestions.suggest_waiting()

    assert MailSuggestion.objects.get().house is None
    assert "Suggestion:" not in alex.get("/inbox/").text


def test_a_failed_suggestion_is_not_retried_and_shows_nothing(alex, suggester, houses):
    waiting()
    suggester.error = AnalysisError("Could not reach the provider.")

    suggestions.suggest_waiting()
    suggestions.suggest_waiting()

    assert len(suggester.prompts) == 1
    assert MailSuggestion.objects.get().error == "Could not reach the provider."
    assert "Suggestion:" not in alex.get("/inbox/").text


def test_matched_mails_and_no_houses_ask_nothing(suggester):
    waiting()  # no houses at all

    suggestions.suggest_waiting()

    assert suggester.prompts == []


def test_without_an_api_key_nothing_is_asked(settings, suggester, houses):
    settings.LLM_API_KEY = ""
    waiting()

    suggestions.suggest_waiting()

    assert suggester.prompts == []


def test_the_scheduler_asks_after_the_mail_check(settings, monkeypatch, suggester, houses):
    from nestlog.core.scheduler import tick

    settings.IMAP_HOST = "bridge"
    box = FakeMailbox()
    box.add(makler_reply(subject="Unterlagen", attachments=()))
    monkeypatch.setattr("nestlog.core.mail.get_mailbox", lambda: box)

    tick(NOW)

    assert len(suggester.prompts) == 1


def test_the_cost_shows_on_admin(alex, suggester, houses):
    waiting()
    suggestions.suggest_waiting()

    page = alex.get("/manage/").text

    assert "Inbox suggestions: $0.000 this month · 1 mails" in page


def test_the_model_is_a_setting(settings):
    settings.LLM_SUGGEST_MODEL = "claude-sonnet-5-5"

    assert suggestions.get_suggester().model == "claude-sonnet-5-5"


def test_a_mail_assigned_before_its_turn_is_skipped(suggester, houses):
    mail = waiting()
    Mail.objects.filter(pk=mail.pk).update(house=houses)

    suggestions.suggest_waiting()

    assert suggester.prompts == []
