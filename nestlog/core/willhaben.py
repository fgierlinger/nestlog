"""Reading willhaben listing pages.

A listing page embeds the listing as JSON in <script id="__NEXT_DATA__">, under
props.pageProps.advertDetails. nestlog reads that JSON, never the visible HTML.
"""

import html
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

USER_AGENT = "Mozilla/5.0 (compatible; nestlog; +https://github.com/fgierlinger/nestlog)"
TIMEOUT = 20


def http_get(url: str) -> tuple[int, bytes]:
    """GET a willhaben page or photo. HTTP errors are answers; network errors raise OSError."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


class ListingParseError(Exception):
    """The page has no readable listing data, e.g. because willhaben changed it."""


@dataclass(frozen=True)
class ListingData:
    listing_id: str
    title: str
    active: bool
    address: str
    price: int | None = None
    living_area: Decimal | None = None
    plot_area: Decimal | None = None
    rooms: Decimal | None = None
    year_built: int | None = None
    heating: str = ""
    hwb: Decimal | None = None
    hwb_class: str = ""
    description: str = ""
    photo_urls: list[str] = field(default_factory=list)
    province: str = ""
    district: str = ""
    municipality: str = ""
    post_code: str = ""
    contact_company: str = ""
    contact_person: str = ""
    contact_phone: str = ""
    contact_email: str = ""


_THOUSANDS = re.compile(r"\d{1,3}(\.\d{3})+")
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def parse_listing(page: str) -> ListingData:
    match = _NEXT_DATA.search(page)
    if not match:
        raise ListingParseError("No __NEXT_DATA__ block on the page.")
    try:
        advert = json.loads(match.group(1))["props"]["pageProps"]["advertDetails"]
        listing_id = str(advert["id"])
    except (ValueError, KeyError, TypeError) as error:
        raise ListingParseError(f"No listing in the page data: {error!r}") from error

    attrs = {
        a.get("name"): (a.get("values") or [None])[0]
        for a in (advert.get("attributes") or {}).get("attribute", [])
    }
    images = (advert.get("advertImageList") or {}).get("advertImage") or []
    location = advert.get("advertAddressDetails") or {}
    return ListingData(
        province=(location.get("province") or "").strip(),
        district=(location.get("district") or "").strip(),
        municipality=(location.get("municipality") or location.get("postalName") or "").strip(),
        post_code=(location.get("postCode") or "").strip(),
        listing_id=listing_id,
        title=(advert.get("description") or "").strip(),
        active=(advert.get("advertStatus") or {}).get("id") == "active",
        address=_address(advert.get("advertAddressDetails") or {}, attrs),
        price=_int(attrs.get("PRICE")),
        living_area=_decimal(attrs.get("ESTATE_SIZE/LIVING_AREA")),
        plot_area=_decimal(attrs.get("PLOT/AREA")),
        rooms=_decimal(attrs.get("NO_OF_ROOMS")),
        year_built=_int(attrs.get("CONSTRUCTION_YEAR")),
        heating=(attrs.get("HEATING") or "").strip(),
        hwb=_decimal(attrs.get("ENERGY_HWB")),
        hwb_class=(attrs.get("ENERGY_HWB_CLASS") or "").strip(),
        description=_text(attrs.get("DESCRIPTION") or ""),
        contact_company=(
            attrs.get("CONTACT/COMPANYNAME") or attrs.get("CONTACT/COMPANY") or ""
        ).strip(),
        contact_person=(attrs.get("CONTACT/NAME") or "").strip(),
        contact_phone=phone(attrs.get("CONTACT/PHONE") or ""),
        contact_email=(attrs.get("CONTACT/EMAIL") or "").strip(),
        photo_urls=[
            url
            for img in images
            if (url := img.get("referenceImageUrl") or img.get("mainImageUrl"))
        ],
    )


def phone(number: str) -> str:
    """willhaben's "00436641234567" as "+43 6641234567"; anything else as given."""
    return re.sub(r"^00(\d{2})", r"+\1 ", number.strip())


def _address(details: dict, attrs: dict) -> str:
    """As precise as the listing gives it: "[street, ]postcode town"."""
    town = " ".join(
        part for part in (details.get("postCode"), details.get("postalName")) if part
    ) or (attrs.get("LOCATION/ADDRESS_2") or "")
    street = (attrs.get("LOCATION/ADDRESS_1") or "").strip()
    return ", ".join(part for part in (street, town) if part)


def _decimal(value) -> Decimal | None:
    """Austrian "1.442,5" and plain "120.5" alike."""
    if value in (None, ""):
        return None
    text = str(value).strip()
    if "," in text or _THOUSANDS.fullmatch(text):
        text = text.replace(".", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _int(value) -> int | None:
    number = _decimal(value)
    return int(number) if number is not None else None


def _text(fragment: str) -> str:
    """The description's HTML as plain text with line breaks."""
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", fragment, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
