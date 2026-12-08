import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from nestlog.core.land_prices import LandPriceFormatError, parse_land_prices, update_land_prices
from nestlog.core.models import LandPrice
from nestlog.core.scheduler import run_due_jobs
from tests.land_price_files import land_price_ods

pytestmark = pytest.mark.django_db

VIENNA = ZoneInfo("Europe/Vienna")
URL = "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise{}.ods"


def test_reads_districts_and_municipalities():
    rows = parse_land_prices(land_price_ods())

    tulln = next(r for r in rows if r.municipality == "Tulln an der Donau")
    assert (tulln.province, tulln.district_code, tulln.district) == (
        "Niederösterreich",
        "321",
        "Tulln",
    )
    assert (tulln.municipality_code, tulln.eur_per_m2) == ("32135", Decimal("346.2"))
    district = next(r for r in rows if r.district_code == "321" and not r.municipality_code)
    assert district.eur_per_m2 == Decimal("237.5")
    assert len(rows) == 7


def test_reads_thousands_with_a_space():
    rows = parse_land_prices(land_price_ods())

    assert next(r for r in rows if r.municipality == "Salzburg").eur_per_m2 == Decimal("1345.4")


def test_a_changed_layout_is_an_error_not_a_guess():
    with pytest.raises(LandPriceFormatError):
        parse_land_prices(land_price_ods(header=("Bezirk", "Gemeinde", "Preis")))
    with pytest.raises(LandPriceFormatError):
        parse_land_prices(b"not a spreadsheet")


def test_first_run_imports_the_newest_published_year(willhaben):
    willhaben[URL.format(2025)] = (200, land_price_ods())

    update_land_prices(dt.date(2026, 12, 7))

    assert LandPrice.objects.filter(year=2025).count() == 7
    assert willhaben.requests == [URL.format(2026), URL.format(2025)]


def test_later_runs_only_ask_for_the_next_year(willhaben):
    willhaben[URL.format(2025)] = (200, land_price_ods())
    update_land_prices(dt.date(2026, 12, 7))
    willhaben.requests.clear()

    update_land_prices(dt.date(2026, 12, 8))

    assert willhaben.requests == [URL.format(2026)]


def test_a_new_year_replaces_the_old_one(willhaben):
    willhaben[URL.format(2025)] = (200, land_price_ods())
    update_land_prices(dt.date(2026, 12, 7))
    newer = {"Niederösterreich": [("321", "Tulln", "", "Bezirksdurchschnitt", "250,0")]}
    willhaben[URL.format(2026)] = (200, land_price_ods(sheets=newer))

    update_land_prices(dt.date(2027, 5, 29))

    assert set(LandPrice.objects.values_list("year", flat=True)) == {2026}
    assert LandPrice.objects.get().eur_per_m2 == Decimal("250.0")


def test_a_broken_file_keeps_the_old_data_and_is_reported(willhaben, alex):
    willhaben[URL.format(2025)] = (200, land_price_ods())
    update_land_prices(dt.date(2026, 12, 7))
    willhaben[URL.format(2026)] = (200, b"broken")

    update_land_prices(dt.date(2027, 5, 29))

    assert LandPrice.objects.filter(year=2025).count() == 7
    page = alex.get("/manage/").text
    assert "Land prices: Statistik Austria 2025, 7 entries" in page
    assert "2026 could not be read" in page


def daily_check(day, hour=5):
    run_due_jobs(dt.datetime(2026, 12, day, hour, 0, tzinfo=VIENNA))


def land_price_line(client):
    page = client.get("/manage/").text
    start = page.index("Land prices:")
    return page[start : page.index("</p>", start)]


def test_admin_shows_when_the_data_was_imported_and_last_checked(willhaben, alex):
    willhaben[URL.format(2025)] = (200, land_price_ods())
    daily_check(8)
    daily_check(9)

    line = land_price_line(alex)

    assert "Statistik Austria 2025, 7 entries" in line
    assert f"imported {timezone.localdate():%d.%m.%Y}" in line  # when it really happened
    assert "last check 09.12.2026 05:00" in line


def test_a_failed_download_is_shown_until_a_check_succeeds(willhaben, alex):
    willhaben[URL.format(2025)] = (200, land_price_ods())
    daily_check(8)
    willhaben[URL.format(2026)] = (200, TimeoutError("timed out"))

    daily_check(9)

    line = land_price_line(alex)
    assert "last check 09.12.2026 05:00" in line
    assert "2026 could not be downloaded: timed out" in line

    del willhaben[URL.format(2026)]
    daily_check(10)

    line = land_price_line(alex)
    assert "last check 10.12.2026 05:00" in line
    assert "could not be downloaded" not in line
