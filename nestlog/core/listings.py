"""Listing URLs: the willhaben listing ID ties mails, the fetcher and houses together."""

import re
from urllib.parse import parse_qs, urlsplit

_TRAILING_ID = re.compile(r"(?:^|-)(\d{6,})$")


def willhaben_listing_id(url: str) -> str | None:
    """The listing ID in a willhaben URL, or None for any other URL.

    Handles both shapes willhaben uses: the readable path that ends in
    `<slug>-<id>/` and `/iad/object?adId=<id>`.
    """
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host != "willhaben.at" and not host.endswith(".willhaben.at"):
        return None
    ad_ids = parse_qs(parts.query).get("adId", [])
    if ad_ids:
        return ad_ids[0] if ad_ids[0].isdigit() else None
    last_segment = parts.path.rstrip("/").rpartition("/")[2]
    match = _TRAILING_ID.search(last_segment)
    return match.group(1) if match else None


def title_from_url(url: str) -> str:
    """A title from the slug: ".../haus-mit-garten-123456789/" → "Haus mit garten"."""
    slug = urlsplit(url).path.rstrip("/").rpartition("/")[2]
    words = _TRAILING_ID.sub("", slug).replace("-", " ").strip()
    return words[:1].upper() + words[1:] if words else "willhaben listing"
