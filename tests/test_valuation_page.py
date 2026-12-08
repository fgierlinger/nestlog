import datetime as dt

import pytest
from django.utils import timezone

from nestlog.core.analysis import analyse_house, run_pending_analyses
from nestlog.core.land_prices import update_land_prices
from nestlog.core.models import House
from tests.land_price_files import land_price_ods

pytestmark = pytest.mark.django_db

ODS = "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise{}.ods"
TULLN = "Tulln an der Donau (Tulln, Niederösterreich)"


@pytest.fixture
def house(alex, willhaben):
    willhaben[ODS.format(2026)] = (404, b"")
    willhaben[ODS.format(2025)] = (200, land_price_ods())
    update_land_prices(dt.date(2026, 12, 7))
    url = alex.post(
        "/houses/new/",
        {"title": "Bungalow", "price": "438500", "living_area": "110", "plot_area": "650"},
    )["Location"]
    alex.post(
        f"{url}edit/",
        {"title": "Bungalow", "living_area": "110", "plot_area": "650", "municipality": TULLN},
    )
    return House.objects.get()


def panel(client, house):
    page = client.get(f"/houses/{house.pk}/").text
    start = page.index('id="valuation"')
    return page[start : page.index("</section>", start)]


def override(client, house, key, value, **headers):
    return client.post(f"/houses/{house.pk}/valuation/", {"key": key, "value": value}, **headers)


def test_the_estimate_is_calculated_and_explained(alex, house, analyst):
    analyse_house(house)

    valuation = panel(alex, house)

    for text in [
        "Estimated value",
        "+5,3 % vs. estimate",
        "€ 225.030",  # land 650 m² × 346.20 €/m²
        "€ 191.400",  # building 110 m² × 2,900 €/m² × 0.60
        "€ 416.430",
        "estimate € 383.116 – € 449.744",
        "asking € 438.500",
        "Statistik Austria, Baugrundstückspreise 2025: Tulln an der Donau",
        "Neubaukosten EFH mittlerer Standard",
        "Baujahr 1926, renoviert",
        "simplified Sachwert estimate, not a professional valuation",
    ]:
        assert text in valuation, text
    assert 'value="346.2"' in valuation
    assert 'value="2900"' in valuation
    assert 'value="0.6"' in valuation


def test_missing_inputs_are_named(alex, willhaben):
    url = alex.post("/houses/new/", {"title": "Haus"})["Location"]

    valuation = panel(alex, House.objects.get(pk=url.strip("/").split("/")[-1]))

    assert "Waiting for: plot area, living area, land price, construction cost" in valuation
    assert "€ " not in valuation


def test_an_override_recalculates_and_shows_who_set_it(alex, house, analyst):
    analyse_house(house)

    response = override(alex, house, "land_price", "400")

    assert response.status_code == 302
    valuation = panel(alex, house)
    assert "€ 260.000" in valuation  # 650 m² × 400 €/m²
    assert "€ 451.400" in valuation
    assert 'class="overridden"' in valuation
    assert f"Your value (alex, {dt.date.today():%d.%m.%Y})" in valuation


def test_an_override_can_be_reset(alex, house, analyst):
    analyse_house(house)
    override(alex, house, "land_price", "400")

    override(alex, house, "land_price", "")

    valuation = panel(alex, house)
    assert 'value="346.2"' in valuation
    assert "overridden" not in valuation


def test_overrides_survive_a_new_analysis(alex, house, analyst):
    analyse_house(house)
    override(alex, house, "construction_cost", "3200")
    analyst.reply = {
        **analyst.reply,
        "valuation": {**analyst.reply["valuation"], "construction_cost_eur_m2": 2500},
    }

    analyse_house(house)

    assert 'value="3200"' in panel(alex, house)


def test_without_an_official_price_the_proposed_one_is_used(alex, analyst):
    analyst.reply = {
        **analyst.reply,
        "valuation": {
            **analyst.reply["valuation"],
            "land_price_eur_m2": 300,
            "land_price_reason": "Geschätzt aus Vergleichsangeboten",
        },
    }
    alex.post("/houses/new/", {"title": "Haus", "living_area": "110", "plot_area": "650"})
    house = House.objects.get()
    analyse_house(house)

    valuation = panel(alex, house)

    assert "€ 195.000" in valuation  # 650 m² × 300 €/m²
    assert "Geschätzt aus Vergleichsangeboten" in valuation


def test_an_invalid_override_is_refused(alex, house, analyst):
    analyse_house(house)

    override(alex, house, "condition_factor", "1.5")
    override(alex, house, "land_price", "viel")

    page = alex.get(f"/houses/{house.pk}/").text
    assert "The condition factor must be between 0 and 1." in page
    assert "Enter a number." in page
    assert "overridden" not in panel(alex, house)


def test_htmx_gets_just_the_panel_back(alex, house, analyst):
    analyse_house(house)

    response = override(alex, house, "land_price", "400", HTTP_HX_REQUEST="true")

    assert response.status_code == 200
    assert response.text.lstrip().startswith('<section class="panel" id="valuation"')
    assert "€ 260.000" in response.text


def test_an_impossible_proposal_counts_as_missing(alex, house, analyst):
    analyst.reply = {
        **analyst.reply,
        "valuation": {**analyst.reply["valuation"], "construction_cost_eur_m2": 0},
    }
    analyse_house(house)

    valuation = panel(alex, house)

    assert "Waiting for: construction cost" in valuation
    assert "€ 0<" not in valuation


def test_answer_syntax_leaking_into_a_reason_is_cut_off(alex, house, analyst):
    reason = 'Hoher Modernisierungsbedarf.","construction_cost_eur_m2":2500}'
    analyst.reply = {
        **analyst.reply,
        "valuation": {**analyst.reply["valuation"], "condition_factor_reason": reason},
    }
    analyse_house(house)

    valuation = panel(alex, house)

    assert "Hoher Modernisierungsbedarf." in valuation
    assert "construction_cost_eur_m2" not in valuation


def test_an_asking_price_far_above_the_estimate_stays_inside_the_box(alex, house, analyst):
    today = f"{timezone.localdate():%d.%m.%Y}"  # not older than the price the house began with
    alex.post(f"/houses/{house.pk}/prices/", {"price": "1100000", "date": today})
    analyse_house(house)

    valuation = panel(alex, house)

    assert '<div class="ask end"' in valuation
    assert "asking € 1.100.000" in valuation
    for text in ["€ 363.960", "estimate € 383.116 – € 449.744", "€ 1.155.000"]:
        assert text in valuation, text


def test_the_panel_is_refreshed_when_a_running_analysis_finishes(alex, house, analyst):
    alex.post(f"/houses/{house.pk}/analyse/")
    assert "Waiting for: construction cost, condition factor" in panel(alex, house)
    run_pending_analyses()

    finished = alex.get(f"/houses/{house.pk}/analysis/", HTTP_HX_REQUEST="true")

    assert finished["HX-Refresh"] == "true"  # the page reloads, with the new estimate
    assert "€ 416.430" in panel(alex, house)


def test_the_panel_is_left_alone_while_the_analysis_runs(alex, house, analyst):
    alex.post(f"/houses/{house.pk}/analyse/")

    running = alex.get(f"/houses/{house.pk}/analysis/", HTTP_HX_REQUEST="true").text

    assert 'id="valuation"' not in running
