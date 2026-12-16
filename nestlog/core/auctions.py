"""Court auctions from the Ediktsdatei: read once a day, shown in the Auctions tab."""

import datetime as dt
import io
import logging
import re
import time
import uuid

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from nestlog.core import edikte
from nestlog.core.models import Auction, EdictRead

log = logging.getLogger(__name__)

PAUSE = 1.5  # seconds between two pages, to go easy on the court's server
PHOTO_EDGE = 1600
# Labels that name the case or a number rather than the property.
_USELESS_LABEL = re.compile(r"^(exekutionssache|exs\b|objekt\s*\d|\d|e\s*\d)", re.I)


def check_auctions(today: dt.date) -> None:
    """Read the search, then each upcoming edict not read before."""
    status, body = edikte.http_get(edikte.search_url())
    if status != 200:
        raise edikte.EdictParseError(f"The search answered HTTP {status}.")
    rows = [row for row in edikte.parse_search(body.decode("utf-8", "replace")) if row.upcoming]
    ids = [row.edict_id for row in rows]
    known = set(EdictRead.objects.filter(edict_id__in=ids).values_list("edict_id", flat=True))
    for row in rows:
        if row.edict_id in known:
            continue
        time.sleep(PAUSE)
        try:
            _read(row)
        except Exception:
            log.exception("Reading edict %s failed", row.edict_id)
    with transaction.atomic():
        Auction.objects.update(listed=False)
        Auction.objects.filter(edicts__edict_id__in=ids).update(listed=True)


def upcoming():
    """The auctions in the tab: still listed and not yet held, soonest first."""
    return Auction.objects.filter(listed=True, auction_at__gte=timezone.now())


def _read(row: edikte.SearchRow) -> None:
    try:
        status, body = edikte.http_get(edikte.edict_url(row.edict_id))
    except OSError as error:
        log.warning("Edict %s: %s", row.edict_id, error)
        return
    if status != 200:
        log.warning("Edict %s: HTTP %s", row.edict_id, status)
        return
    edict = edikte.parse_edict(body.decode("utf-8", "replace"), row.edict_id)
    with transaction.atomic():
        auction = Auction.objects.filter(register_key=edict.register_key).first()
        if auction is None or _newer(edict, auction):
            auction = _apply(auction or Auction(register_key=edict.register_key), edict)
        EdictRead.objects.create(edict_id=row.edict_id, kind=row.kind, auction=auction)
    if not auction.photo and edict.photo_urls:
        _store_photo(auction, edict.photo_urls[0])


def _newer(edict: edikte.Edict, auction: Auction) -> bool:
    return (edict.changed_on or dt.date.min) >= (auction.changed_on or dt.date.min)


def _apply(auction: Auction, edict: edikte.Edict) -> Auction:
    auction.edict_id, auction.edict_kind = edict.edict_id, edict.kind
    auction.title = title(edict)
    for name in [
        "court", "case_number", "changed_on", "auction_at", "place", "street", "post_code",
        "town", "category", "description", "plot_area", "living_area", "estimate",
        "minimum_bid", "photo_urls",
    ]:  # fmt: skip
        setattr(auction, name, getattr(edict, name))
    auction.files = [list(file) for file in edict.files]
    auction.save()
    return auction


def title(edict: edikte.Edict) -> str:
    """The object's label, unless it only names the case: then category and town."""
    if edict.title and not _USELESS_LABEL.match(edict.title):
        return edict.title
    category = edict.category.split(",")[0].strip() or "Property"
    return f"{category} in {edict.town}" if edict.town else category


def _store_photo(auction: Auction, url: str) -> None:
    time.sleep(PAUSE)
    try:
        status, body = edikte.http_get(url)
    except OSError as error:
        log.warning("Auction photo %s: %s", url, error)
        return
    if status != 200:
        return
    try:
        image = Image.open(io.BytesIO(body)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        return
    image.thumbnail((PHOTO_EDGE, PHOTO_EDGE))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    auction.photo.save(f"{uuid.uuid4().hex[:12]}.jpg", ContentFile(out.getvalue()))
