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
    """Uploaded files (and backups) go to a fresh directory per test."""
    settings.MEDIA_ROOT = settings.DATA_DIR = tmp_path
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


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never reach the internet; the `willhaben` fixture answers instead."""

    def refuse(url):
        raise AssertionError(f"A test tried to fetch {url}; use the willhaben fixture.")

    monkeypatch.setattr("nestlog.core.willhaben.http_get", refuse)
    monkeypatch.setattr("nestlog.core.edikte.http_get", refuse)
    monkeypatch.setattr("nestlog.core.auctions.PAUSE", 0)


@pytest.fixture
def willhaben(monkeypatch):
    fake = FakeWillhaben()
    monkeypatch.setattr("nestlog.core.willhaben.http_get", fake.http_get)
    return fake


@pytest.fixture
def edikte(monkeypatch):
    """Answers for the Ediktsdatei, like `willhaben` for willhaben."""
    fake = FakeWillhaben()
    monkeypatch.setattr("nestlog.core.edikte.http_get", fake.http_get)
    return fake


REPLY = {
    "summary": "Gepflegtes Einfamilienhaus mit Garten in ruhiger Lage.",
    "questions_for_makler": [
        "Wann wurde das Dach zuletzt saniert?",
        "Gibt es Feuchtigkeit im Keller?",
    ],
    "advice": ["Keller bei der Besichtigung auf Feuchtigkeit prüfen."],
    "verdict": "+",
    "verdict_reason": "Passt zu Budget und Region.",
    "verdict_explanation": "Der Preis liegt unter dem komfortablen Budget, der Garten ist groß.",
    "valuation": {
        "land_price_eur_m2": None,
        "land_price_reason": "",
        "construction_cost_eur_m2": 2900,
        "construction_cost_reason": "Neubaukosten EFH mittlerer Standard, Niederösterreich",
        "condition_factor": 0.6,
        "condition_factor_reason": "Baujahr 1926, renoviert: ca. 40 % Abschlag",
    },
    "address": {"found_in": "", "address": ""},
}


class FakeAnalyst:
    """Stands in for the LLM: records each input and answers with `reply`."""

    model = "claude-opus-5-5"

    def __init__(self):
        self.inputs = []
        self.reply = dict(REPLY)
        self.usage = {"input_tokens": 40000, "output_tokens": 3000}
        self.error = None

    def analyse(self, analysis_input):
        from nestlog.core.llm import AnalystReply

        self.inputs.append(analysis_input)
        if self.error:
            raise self.error
        return AnalystReply(data=self.reply, model=self.model, usage=self.usage)


@pytest.fixture(autouse=True)
def llm_key(settings):
    settings.LLM_API_KEY = "test-key"
    settings.LLM_MODEL = "claude-opus-5-5"


@pytest.fixture
def analyst(monkeypatch):
    fake = FakeAnalyst()
    monkeypatch.setattr("nestlog.core.analysis.get_analyst", lambda: fake)
    return fake
