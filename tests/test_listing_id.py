import pytest

from nestlog.core.listings import willhaben_listing_id


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://www.willhaben.at/iad/immobilien/d/haus-kaufen/niederoesterreich/tulln/"
            "bungalow-mit-garten-1234567890/",
            "1234567890",
        ),
        (
            "https://www.willhaben.at/iad/immobilien/d/haus-kaufen/wien/wien-1220-donaustadt/"
            "reihenhaus-987654321?checkoutReferrer=share",
            "987654321",
        ),
        ("https://www.willhaben.at/iad/object?adId=998877665", "998877665"),
        ("http://willhaben.at/iad/object?adId=998877665&utm_source=mail", "998877665"),
        ("https://www.willhaben.at/iad/immobilien/d/haus-kaufen/x/y/123456789/", "123456789"),
    ],
)
def test_reads_the_id_from_willhaben_urls(url, expected):
    assert willhaben_listing_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.immobilienscout24.at/expose/1234567890",
        "https://willhaben.at.example.org/iad/object?adId=998877665",
        "https://www.willhaben.at/iad/immobilien/haus-kaufen/niederoesterreich",
        "https://www.willhaben.at/iad/object?adId=abc",
        "not a url",
        "",
    ],
)
def test_other_urls_have_no_id(url):
    assert willhaben_listing_id(url) is None
