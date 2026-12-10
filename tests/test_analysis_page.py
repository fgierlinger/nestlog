import pytest
from django.utils import timezone

from nestlog.core.analysis import run_pending_analyses
from nestlog.core.listing_check import check_listings
from tests.test_check_listings import DAY1, listing, watched_house  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def house(alex, listing):  # noqa: F811
    url = watched_house(alex)
    check_listings(DAY1)
    alex.post(f"{url}analyse/")
    return url


def test_a_running_analysis_is_shown_and_checked_every_few_seconds(alex, house):
    page = alex.get(house).text

    assert "Analysis in progress…" in page
    assert f'hx-get="{house}analysis/"' in page
    assert 'hx-trigger="every 3s"' in page
    assert "htmx.min" in page


def test_the_panel_stops_checking_once_the_analysis_is_done(alex, house, analyst):
    run_pending_analyses()

    panel = alex.get(f"{house}analysis/").text

    assert 'hx-trigger="every 3s"' not in panel
    assert "Passt zu Budget und Region." in panel


def test_the_result_shows_verdict_sections_and_cost(alex, house, analyst):
    run_pending_analyses()

    page = alex.get(house).text

    today = timezone.localdate().strftime("%d.%m.%Y")
    assert f"v1 · {today} · Opus 5.5 · $0,22" in page
    assert '<span class="verdict plus"' in page
    for text in [
        "Passt zu Budget und Region.",
        "Der Preis liegt unter dem komfortablen Budget",
        "Gepflegtes Einfamilienhaus",
        "Questions for the makler",
        "Wann wurde das Dach zuletzt saniert?",
        "Advice and what to look for",
        "Keller bei der Besichtigung auf Feuchtigkeit prüfen.",
        "Analyse again",
    ]:
        assert text in page, text


def test_the_house_shows_the_cost_of_all_its_analyses(alex, house, analyst):
    run_pending_analyses()
    alex.post(f"{house}analyse/")
    run_pending_analyses()

    page = alex.get(house).text

    assert "v2 · " in page
    assert "All analyses of this house: $0,44" in page


def test_changed_criteria_are_pointed_out(alex, house, analyst):
    run_pending_analyses()
    assert "Criteria changed since this analysis" not in alex.get(house).text

    alex.post("/criteria/", {"max_price": "500000"})

    assert "Criteria changed since this analysis" in alex.get(house).text


def test_cheap_analyses_show_a_fraction_of_a_cent(alex, house, analyst):
    analyst.model = "claude-haiku-5-5"
    run_pending_analyses()

    assert "Haiku 5.5 · $0,006" in alex.get(house).text


def test_list_and_board_show_the_verdict(alex, house, analyst):
    analyst.reply["verdict"] = "-"
    run_pending_analyses()

    assert '<span class="verdict minus"' in alex.get("/?view=list").text
    assert '<span class="verdict minus"' in alex.get("/?view=board").text
