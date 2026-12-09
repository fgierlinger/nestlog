"""Reading a house's willhaben listing and applying it to the house.

Used by the daily check and, later, when a listing link is pasted. Values
entered by hand always win: the listing only fills fields that are empty.
"""

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePath
from urllib.parse import urlsplit

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from nestlog.core import facts, willhaben
from nestlog.core.analysis import request_analysis
from nestlog.core.models import (
    Analysis,
    House,
    Listing,
    ListingPhoto,
    ListingSnapshot,
    PricePoint,
)

log = logging.getLogger(__name__)

# House fields the listing may fill while they are empty.
FILLABLE = ["living_area", "plot_area", "rooms", "year_built", "heating", "hwb"]
FACTS = [*FILLABLE, "hwb_class", "price"]


def check_listings(today: dt.date) -> None:
    """Read every willhaben listing once per day."""
    due = (
        Listing.objects.exclude(willhaben_id=None)
        .exclude(checked_on=today)
        .exclude(house__status__in=[House.Status.REJECTED, House.Status.BOUGHT])
    )
    for listing in due.select_related("house"):
        try:
            update_from_listing(listing, today)
        except Exception:
            log.exception("Checking listing %s failed", listing.willhaben_id)


def update_from_listing(listing: Listing, today: dt.date, analyse: bool = True) -> None:
    listing.checked_on = today
    try:
        status, body = willhaben.http_get(listing.url)
    except OSError as error:
        log.warning("Listing %s: %s", listing.willhaben_id, error)
        return _read_failed(listing, today)
    if status in (404, 410):
        return _offline(listing, today)
    if status != 200:
        log.warning("Listing %s: HTTP %s", listing.willhaben_id, status)
        return _read_failed(listing, today)
    try:
        data = willhaben.parse_listing(body.decode("utf-8", "replace"))
    except willhaben.ListingParseError as error:
        log.warning("Listing %s: %s", listing.willhaben_id, error)
        return _read_failed(listing, today)

    listing.read_failing_since = None
    if not data.active:
        return _offline(listing, today)
    listing.offline_since = listing.offline_noticed_at = None
    listing.province, listing.district = data.province, data.district
    listing.municipality, listing.post_code = data.municipality, data.post_code
    with transaction.atomic():
        listing.save()
        known = listing.latest_snapshot
        snapshot = _snapshot(listing, data, today)
        _apply(listing.house, data, snapshot, today)
    if analyse and snapshot != known:
        request_analysis(listing.house, Analysis.Trigger.AUTO, today)


def _read_failed(listing, today):
    listing.read_failing_since = listing.read_failing_since or today
    listing.save()


def _offline(listing, today):
    if listing.offline_since is None:
        listing.offline_since, listing.offline_noticed_at = today, timezone.now()
    listing.save()


def _facts(data) -> dict:
    return {
        name: (str(value) if value is not None else None)
        for name in FACTS
        if (value := getattr(data, name)) not in (None, "")
    }


def _snapshot(listing, data, today) -> ListingSnapshot:
    """The latest snapshot, or a new one if the listing changed."""
    latest = listing.latest_snapshot
    current = (data.title, data.description, _facts(data), data.photo_urls)
    if latest and (latest.title, latest.description, latest.facts, latest.photo_urls) == current:
        return latest
    snapshot = listing.snapshots.create(
        taken_on=today,
        title=data.title,
        description=data.description,
        facts=_facts(data),
        photo_urls=data.photo_urls,
    )
    _store_photos(listing, snapshot)
    return snapshot


def _store_photos(listing, snapshot):
    """Download new photos; photos known from earlier snapshots are reused."""
    known = {
        photo.source_url: photo.file.name
        for photo in ListingPhoto.objects.filter(snapshot__listing=listing)
    }
    new_urls = [url for url in snapshot.photo_urls if url not in known]
    with ThreadPoolExecutor(max_workers=6) as pool:
        downloaded = dict(zip(new_urls, pool.map(_download, new_urls), strict=True))
    for position, url in enumerate(snapshot.photo_urls, start=1):
        photo = ListingPhoto(snapshot=snapshot, position=position, source_url=url)
        if url in known:
            photo.file.name = known[url]
        elif downloaded.get(url):
            name = PurePath(urlsplit(url).path).name or "photo.jpg"
            photo.file.save(name, ContentFile(downloaded[url]), save=False)
        else:
            continue
        photo.save()


def _download(url) -> bytes | None:
    try:
        status, body = willhaben.http_get(url)
    except OSError as error:
        log.warning("Photo %s: %s", url, error)
        return None
    return body if status == 200 else None


def _apply(house: House, data, snapshot, today):
    changed = []
    for name in FILLABLE:
        value = getattr(data, name)
        if getattr(house, name) in (None, "") and value not in (None, ""):
            setattr(house, name, value)
            changed.append(name)
    if not house.address and data.address:
        house.address = data.address
        house.address_precision = House.Precision.APPROXIMATE
        changed += ["address", "address_precision"]
    first_photo = snapshot.photos.first()
    if not house.photo and first_photo:
        with first_photo.file.open("rb") as source:
            name = PurePath(first_photo.file.name).name
            house.photo.save(name, ContentFile(source.read()), save=False)
        changed.append("photo")
    if changed:
        house.save(update_fields=changed)
        for field in changed:
            if field in facts.TRACKED:
                facts.record(house, field, facts.Source.LISTING)
    facts.fill_contact(
        house, {field: getattr(data, field) for field in facts.CONTACT}, facts.Source.LISTING
    )
    if data.price is not None and data.price != house.current_price:
        house.prices.create(date=today, price=data.price, source=PricePoint.Source.FETCHER)
