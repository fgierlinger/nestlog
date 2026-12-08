"""Creating houses: from a willhaben listing (pasted link or mail) or from a mail alone."""

import re

from nestlog.core.listing_check import update_from_listing
from nestlog.core.listings import title_from_url, willhaben_listing_id
from nestlog.core.models import House, Listing

LINK = re.compile(r"https?://(?:[\w-]+\.)*willhaben\.at/[^\s<>\"')]+", re.IGNORECASE)
CODE = re.compile(r"willhaben-Code:\s*(\d{5,})", re.IGNORECASE)
# Subject noise around a listing title, from willhaben and from makler mails.
PREFIXES = re.compile(
    r"^\s*(?:(?:AW|RE|WG|FW|FWD)\s*:\s*|Anfrage zu(?:m Objekt)?\s+|Expos[eé]\s*[-–:]\s*)",
    re.IGNORECASE,
)
SUFFIX = re.compile(r"\s*\(no-reply@willhaben\.at\)\s*$", re.IGNORECASE)
TITLE_LENGTH = House._meta.get_field("title").max_length


def listing_in_mail(mail) -> tuple[str, str] | None:
    """(URL, willhaben ID) of the listing a mail is about: a link first, else the code."""
    text = f"{mail.subject}\n{mail.text}"
    for match in LINK.finditer(text):
        url = match.group(0).rstrip(".,;")
        listing_id = willhaben_listing_id(url)
        if listing_id:
            return url, listing_id
    code = CODE.search(text)
    if code:
        return f"https://www.willhaben.at/iad/object?adId={code.group(1)}", code.group(1)
    return None


def title_from_subject(subject: str) -> str:
    title = SUFFIX.sub("", subject or "")
    previous = None
    while previous != title:
        previous, title = title, PREFIXES.sub("", title)
    title = title.strip().strip("\"„“”'").strip()
    return title[:TITLE_LENGTH] or "House from mail"


def known_house(listing_id: str) -> House | None:
    listing = Listing.objects.filter(willhaben_id=listing_id).select_related("house").first()
    return listing.house if listing else None


def house_from_listing(url: str, listing_id: str, today, status=House.Status.WATCHING) -> House:
    """A new house for a willhaben listing, read at once as by the daily check."""
    house = House.objects.create(title=title_from_url(url), status=status)
    listing = house.listings.create(url=url, willhaben_id=listing_id)
    update_from_listing(listing, today)
    snapshot = listing.latest_snapshot
    if snapshot and snapshot.title:
        house.title = snapshot.title[:TITLE_LENGTH]
        house.save(update_fields=["title"])
    return house
