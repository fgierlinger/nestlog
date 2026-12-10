import re

import pytest

from nestlog.core.analysis import run_pending_analyses
from nestlog.core.listing_check import check_listings
from tests.test_check_listings import DAY1, listing, watched_house  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def page(alex, listing, analyst):  # noqa: F811
    url = watched_house(alex)
    check_listings(DAY1)
    alex.post(f"{url}analyse/")
    run_pending_analyses()
    return alex.get(url).text


def section(page, element_id):
    start = page.index(f'id="{element_id}"')
    return page[start : page.index("</section>", start)]


def test_the_verdict_has_its_own_panel(page):
    verdict = section(page, "verdict")

    assert "<h2>Verdict</h2>" in verdict
    assert '<span class="verdict plus"' in verdict
    assert "Passt zu Budget und Region." in verdict
    assert "<summary>Full explanation</summary>" in verdict
    assert 'href="/criteria/"' in verdict


def test_the_verdict_panel_comes_before_the_analysis_and_after_the_price(page):
    assert page.index("Asking price") < page.index('id="verdict"') < page.index('id="analysis"')


def test_the_analysis_has_three_tabs_with_the_first_one_open(page):
    analysis = section(page, "analysis")

    tabs = re.findall(r'role="tab"[^>]*aria-selected="(true|false)"[^>]*>([^<]+)<', analysis)
    assert tabs == [
        ("true", "Summary"),
        ("false", "Questions for the makler"),
        ("false", "Advice and what to look for"),
    ]
    panels = re.findall(r'<div role="tabpanel"[^>]*?( hidden)?>', analysis)
    assert panels == ["", " hidden", " hidden"]


def test_each_tab_holds_its_content(page):
    analysis = section(page, "analysis")
    panels = analysis.split('role="tabpanel"')[1:]

    assert "Gepflegtes Einfamilienhaus" in panels[0]
    assert "Wann wurde das Dach zuletzt saniert?" in panels[1]
    assert "Keller bei der Besichtigung auf Feuchtigkeit prüfen." in panels[2]


def test_the_tabs_script_is_loaded(page):
    assert "nestlog/tabs" in page
