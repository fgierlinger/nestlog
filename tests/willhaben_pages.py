"""Invented willhaben listing pages with the structure of the real ones (December 2026).

Real pages embed the listing as JSON in <script id="__NEXT_DATA__">, under
props.pageProps.advertDetails. Attributes are a list of {name, values}; numbers
use a decimal comma. Only the parts nestlog reads are reproduced here.
"""

import json

URL = (
    "https://www.willhaben.at/iad/immobilien/d/haus-kaufen/niederoesterreich/baden/"
    "haus-mit-garten-in-beispielsdorf-1234567890/"
)

ATTRIBUTES = {
    "PRICE": "554000",
    "PRICE_FOR_DISPLAY": "€ 554.000",
    "ESTATE_SIZE/LIVING_AREA": "120,11",
    "PLOT/AREA": "327",
    "NO_OF_ROOMS": "5",
    "CONSTRUCTION_YEAR": "1926",
    "HEATING": "Gasheizung",
    "ENERGY_HWB": "88",
    "ENERGY_HWB_CLASS": "C",
    "DESCRIPTION": "<strong>Schönes Haus</strong> mit Garten.<br><br>Ruhige Lage.",
    "LOCATION/ADDRESS_2": "Beispielsdorf",
    "LOCATION/ADDRESS_3": "Baden",
    "LOCATION/ADDRESS_4": "Niederösterreich",
    "CONTACT/NAME": "Erika Musterfrau",
}

# Full-size photos (referenceImageUrl); mainImageUrl is a small "_hoved" preview.
PHOTOS = [
    "https://cache.willhaben.at/mmo/0/123/456/7890_1.jpg",
    "https://cache.willhaben.at/mmo/0/123/456/7890_2.jpg",
]


def listing_page(
    *,
    listing_id="1234567890",
    title="Haus mit Garten in Beispielsdorf",
    status="active",
    attributes=None,
    photos=PHOTOS,
    post_code="2511",
    town="Beispielsdorf",
    district="Baden",
    province="Niederösterreich",
):
    """A listing page; `attributes` overrides ATTRIBUTES, None as a value removes one."""
    merged = {**ATTRIBUTES, **(attributes or {})}
    advert = {
        "id": listing_id,
        "description": title,
        "advertStatus": {"id": status, "description": "aktiv", "statusId": 50},
        "attributes": {
            "attribute": [
                {"name": name, "values": [value]}
                for name, value in merged.items()
                if value is not None
            ]
        },
        "advertImageList": {
            "advertImage": [
                {
                    "id": i,
                    "description": "Bild",
                    "mainImageUrl": url.replace(".jpg", "_hoved.jpg"),
                    "referenceImageUrl": url,
                }
                for i, url in enumerate(photos)
            ]
        },
        "advertAddressDetails": {
            "addressLines": {"value": [town, district, province]},
            "postCode": post_code,
            "postalName": town,
            "municipality": town,
            "district": district,
            "province": province,
        },
    }
    data = {"props": {"pageProps": {"advertDetails": advert}}, "page": "/iad/immobilien/d/[...seo]"}
    return (
        "<!DOCTYPE html><html><head><title>willhaben</title></head><body>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
        "</body></html>"
    )
