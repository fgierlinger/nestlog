import pytest

from nestlog.core.analysis import request_analysis, run_pending_analyses
from nestlog.core.listing_check import check_listings
from nestlog.core.llm import AnalysisError
from nestlog.core.models import Analysis, House
from tests.test_check_listings import DAY1, DAY2, listing, watched_house  # noqa: F401
from tests.willhaben_pages import URL, listing_page

pytestmark = pytest.mark.django_db


def states():
    return [(a.trigger, a.state) for a in Analysis.objects.order_by("id")]


# Only documents start an analysis by themselves (test_documents, test_mail_matching).


def test_a_new_listing_starts_no_analysis(alex, listing):  # noqa: F811
    watched_house(alex)

    check_listings(DAY1)

    assert states() == []


def test_a_changed_listing_starts_no_analysis(alex, listing, analyst):  # noqa: F811
    url = watched_house(alex)
    check_listings(DAY1)
    alex.post(f"{url}analyse/")
    run_pending_analyses()
    listing[URL] = (200, listing_page(attributes={"PRICE": "529000"}).encode())

    check_listings(DAY2)

    assert states() == [("manual", "done")]
    assert "New since this analysis: listing changed" in alex.get(url).text


def test_pending_analyses_are_run(alex, listing, analyst):  # noqa: F811
    url = watched_house(alex)
    check_listings(DAY1)
    alex.post(f"{url}analyse/")

    run_pending_analyses()

    assert states() == [("manual", "done")]
    assert len(analyst.inputs) == 1


def test_at_most_one_automatic_analysis_per_house_and_day(alex, listing, analyst):  # noqa: F811
    watched_house(alex)
    check_listings(DAY1)
    house = House.objects.get()
    request_analysis(house, Analysis.Trigger.AUTO, DAY1)
    run_pending_analyses()

    assert request_analysis(house, Analysis.Trigger.AUTO, DAY1) is None
    assert states() == [("auto", "done")]


def test_the_button_always_queues_but_never_twice(alex, listing, analyst):  # noqa: F811
    house = watched_house(alex)
    check_listings(DAY1)

    alex.post(f"{house}analyse/")
    alex.post(f"{house}analyse/")

    assert states() == [("manual", "pending")]
    assert Analysis.objects.order_by("id").last().requested_by.username == "alex"


def test_a_failed_analysis_shows_its_error_and_can_be_retried(alex, listing, analyst):  # noqa: F811
    house = watched_house(alex)
    check_listings(DAY1)
    alex.post(f"{house}analyse/")
    analyst.error = AnalysisError("The API key was not accepted.")

    run_pending_analyses()

    assert states() == [("manual", "failed")]
    assert "The API key was not accepted." in alex.get(house).text

    analyst.error = None
    alex.post(f"{house}analyse/")
    run_pending_analyses()
    assert states() == [("manual", "failed"), ("manual", "done")]


def test_without_an_api_key_nothing_is_queued(alex, listing, settings):  # noqa: F811
    settings.LLM_API_KEY = ""
    house = watched_house(alex)
    check_listings(DAY1)

    alex.post(f"{house}analyse/")

    assert states() == []
    assert "NESTLOG_LLM_API_KEY" in alex.get(house).text
