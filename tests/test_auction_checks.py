"""Which auctions suit the couple: a free price rule first, then a cheap LLM verdict."""

import datetime as dt
import re
from decimal import Decimal

import pytest
from django.utils import timezone

from nestlog.core import auctions
from nestlog.core.llm import AnalysisError, AnalystReply
from nestlog.core.models import Auction, AuctionCheck, SearchProfile

pytestmark = pytest.mark.django_db

LATER = timezone.now() + dt.timedelta(days=30)


class FakeJudge:
    model = "claude-haiku-5-5"

    def __init__(self):
        self.texts = []
        self.reply = {"verdict": "+", "verdict_reason": "Passt in die Region und ins Budget."}
        self.error = None

    def judge(self, text):
        self.texts.append(text)
        if self.error:
            raise self.error
        return AnalystReply(
            data=self.reply, model=self.model, usage={"input_tokens": 2500, "output_tokens": 200}
        )


@pytest.fixture
def judge(monkeypatch):
    fake = FakeJudge()
    monkeypatch.setattr("nestlog.core.auctions.get_judge", lambda: fake)
    return fake


@pytest.fixture
def criteria():
    profile = SearchProfile.load()
    profile.max_price = 400000
    profile.region = "Kärnten, rund um Klagenfurt"
    profile.save()
    return profile


def auction(title="Einfamilienhaus mit Garten", minimum_bid=160000, n=1, verdict="", **fields):
    """An upcoming auction; with a `verdict`, already checked."""
    found = Auction.objects.create(
        register_key=f"99001/{n}",
        edict_id=f"{n:032x}",
        edict_kind="Versteigerung",
        title=title,
        court="BG Beispielstadt",
        case_number=f"12 E {n}/26k",
        auction_at=fields.pop("auction_at", LATER + dt.timedelta(days=n)),
        street="Wiesenweg 7",
        post_code="9020",
        town="Klagenfurt",
        category="Einfamilienhaus",
        description="Einfamilienhaus mit Keller, Baujahr 1978.",
        living_area=Decimal("142.5"),
        plot_area=Decimal("812"),
        estimate=minimum_bid * 2 if minimum_bid else None,
        minimum_bid=minimum_bid,
        **fields,
    )
    if verdict:
        found.checks.create(verdict=verdict, verdict_reason="Passt.", model="claude-haiku-5-5")
    return found


def test_an_auction_within_budget_gets_a_verdict(judge, criteria):
    leni = auction()

    auctions.judge_auctions()

    check = leni.checks.get()
    assert (check.verdict, check.verdict_reason) == ("+", "Passt in die Region und ins Budget.")
    assert check.model == "claude-haiku-5-5"
    assert check.cost_usd == Decimal("0.0004")  # 2500 × $0.10 + 200 × $0.50 per million
    assert check.criteria_as_of == criteria.changed_at


def test_the_llm_reads_the_criteria_and_the_edict_but_no_files(judge, criteria):
    auction(files=[["Langgutachten", "Gutachten.pdf", "https://example.org/g.pdf"]])

    auctions.judge_auctions()

    text = judge.texts[0]
    for part in [
        "Kärnten, rund um Klagenfurt",
        "Maximum price (€): 400000",
        "Einfamilienhaus mit Garten",
        "9020 Klagenfurt",
        "Schätzwert: € 320.000",
        "Geringstes Gebot: € 160.000",
        "Baujahr 1978",
    ]:
        assert part in text, part
    assert "Gutachten.pdf" not in text


def test_over_budget_is_never_sent_to_the_llm(judge, criteria):
    auction(minimum_bid=450000)

    auctions.judge_auctions()

    assert judge.texts == []


def test_without_prices_the_llm_decides(judge, criteria):
    auction(minimum_bid=None)

    auctions.judge_auctions()

    assert len(judge.texts) == 1


def test_each_auction_is_judged_once(judge, criteria):
    auction()
    auctions.judge_auctions()
    auctions.judge_auctions()

    assert len(judge.texts) == 1


def test_changed_criteria_judge_again(judge, criteria, alex):
    leni = auction()
    auctions.judge_auctions()

    alex.post("/criteria/", {"max_price": "400000", "region": "Steiermark"})
    judge.reply = {"verdict": "-", "verdict_reason": "Liegt nicht in der Steiermark."}
    auctions.judge_auctions()

    assert len(judge.texts) == 2
    assert leni.checks.first().verdict == "-"


def test_a_failed_check_is_kept_and_tried_again_a_day_later(judge, criteria):
    leni = auction()
    judge.error = AnalysisError("Rate limited by the provider; try again later.")
    auctions.judge_auctions()
    assert leni.checks.get().error.startswith("Rate limited")

    judge.error = None
    auctions.judge_auctions()
    assert leni.checks.count() == 1

    AuctionCheck.objects.update(at=timezone.now() - dt.timedelta(days=1, minutes=1))
    auctions.judge_auctions()
    assert leni.checks.first().verdict == "+"


def test_without_an_api_key_nothing_is_judged(judge, criteria, settings):
    settings.LLM_API_KEY = ""
    auction()

    auctions.judge_auctions()

    assert judge.texts == []


def test_past_auctions_are_not_judged(judge, criteria):
    auction(auction_at=timezone.now() - dt.timedelta(days=1), n=9)

    auctions.judge_auctions()

    assert judge.texts == []


# The tab: Suitable and All


def tab(client, query=""):
    page = client.get(f"/auctions/{query}").text
    start = page.index('id="auctions"')
    return page[start : page.index("</main>", start)]


@pytest.fixture
def three(judge, criteria):
    """One that fits, one the LLM rejects, one over budget."""
    auction("Haus Leni", n=1)
    auction("Waldhaus", n=2)
    auction("Villa am See", minimum_bid=900000, n=3)
    judge.reply = {"verdict": "+", "verdict_reason": "Passt gut."}
    auctions.judge_auctions(limit=1)
    judge.reply = {"verdict": "-", "verdict_reason": "Kein Garten."}
    auctions.judge_auctions()


def test_suitable_shows_what_fits_and_is_the_default(alex, three):
    html = tab(alex)

    assert "Haus Leni" in html and "Passt gut." in html
    assert '<span class="verdict plus"' in html
    assert "Waldhaus" not in html and "Villa am See" not in html
    assert 'href="?" aria-current="true"' in html


def test_all_shows_every_upcoming_auction_with_why(alex, three):
    html = tab(alex, "?show=all")
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())

    assert "Haus Leni" in text and "Waldhaus" in text and "Villa am See" in text
    assert "Kein Garten." in text
    assert "Geringstes Gebot above your maximum price" in text


def test_an_auction_waiting_for_its_check_is_not_suitable_yet(alex, judge, criteria):
    auction("Haus Leni")

    assert "Haus Leni" not in tab(alex)
    assert "1 auction is still waiting for its check" in tab(alex)
    assert "Not checked yet" in tab(alex, "?show=all")
    assert 'Auctions <span class="count"' not in alex.get("/").text


def test_without_an_api_key_the_price_rule_alone_decides(alex, criteria, settings):
    settings.LLM_API_KEY = ""
    auction("Haus Leni")
    auction("Villa am See", minimum_bid=900000, n=2)

    assert "Haus Leni" in tab(alex)
    assert "Villa am See" not in tab(alex)
    assert "waiting for its check" not in tab(alex)


def test_the_tab_counts_the_suitable_ones(alex, three):
    assert re.search(r'Auctions <span class="count"[^>]*>1</span>', alex.get("/").text)


def test_admin_shows_what_the_checks_cost(alex, three):
    page = " ".join(re.sub(r"<[^>]+>", " ", alex.get("/manage/").text).split())

    assert "Auction checks: this month $0,001 · 2 checks" in page


# The request


def judge_answering(stop_reason, text, sent):
    from types import SimpleNamespace

    from nestlog.core.llm import AuctionJudge

    message = SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        model="claude-haiku-5-5",
        usage=SimpleNamespace(input_tokens=2500, output_tokens=200),
    )
    real = AuctionJudge(api_key="test")

    def create(**request):
        sent.append(request)
        return message

    real.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return real


def test_the_check_asks_haiku_for_a_verdict_and_a_reason():
    sent = []
    judge = judge_answering("end_turn", '{"verdict": "~", "verdict_reason": "Unklar."}', sent)

    reply = judge.judge("## Search criteria\n- Region: Kärnten")

    assert reply.data == {"verdict": "~", "verdict_reason": "Unklar."}
    request = sent[0]
    assert request["model"] == "claude-haiku-5-5"
    assert request["output_config"]["format"]["schema"]["required"] == [
        "verdict",
        "verdict_reason",
    ]
    assert request["messages"][0]["content"].startswith("## Search criteria")


def test_a_cut_off_check_still_carries_its_cost():
    judge = judge_answering("max_tokens", '{"verdict": "', [])

    with pytest.raises(AnalysisError) as raised:
        judge.judge("text")

    assert raised.value.usage["input_tokens"] == 2500
