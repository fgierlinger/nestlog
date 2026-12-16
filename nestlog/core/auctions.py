"""Court auctions from the Ediktsdatei: read once a day, shown in the Auctions tab."""

import datetime as dt
import io
import logging
import re
import time
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from nestlog.core import documents, edikte, pricing
from nestlog.core.analysis import CRITERIA, analyses_enabled, request_analysis
from nestlog.core.llm import AnalysisError, AuctionJudge
from nestlog.core.models import (
    Analysis,
    Auction,
    AuctionCheck,
    AuctionNews,
    Document,
    EdictRead,
    House,
    PricePoint,
    SearchProfile,
)

log = logging.getLogger(__name__)
News = AuctionNews

PAUSE = 1.5  # seconds between two pages, to go easy on the court's server
PHOTO_EDGE = 1600
# Labels that name the case or a number rather than the property.
_USELESS_LABEL = re.compile(r"^(exekutionssache|exs\b|objekt\s*\d|\d|e\s*\d|ez\s*\d)", re.I)


def check_auctions(today: dt.date) -> None:
    """Read the search, then each upcoming edict not read before, and every edict that may
    concern a watched auction; read a watched auction's own edict again for corrections."""
    status, body = edikte.http_get(edikte.search_url())
    if status != 200:
        raise edikte.EdictParseError(f"The search answered HTTP {status}.")
    rows = edikte.parse_search(body.decode("utf-8", "replace"))
    watched = list(Auction.objects.filter(house__isnull=False))
    ids = [row.edict_id for row in rows]
    known = set(EdictRead.objects.filter(edict_id__in=ids).values_list("edict_id", flat=True))
    for row in rows:
        if row.edict_id in known or not (row.upcoming or _concerns(row, watched)):
            continue
        time.sleep(PAUSE)
        try:
            _read(row)
        except Exception:
            log.exception("Reading edict %s failed", row.edict_id)
    for auction in watched:
        try:
            _read_again(auction)
        except Exception:
            log.exception("Reading the edict of auction %s again failed", auction.pk)
    upcoming_ids = [row.edict_id for row in rows if row.upcoming]
    with transaction.atomic():
        was_listed = set(Auction.objects.filter(listed=True).values_list("pk", flat=True))
        Auction.objects.update(listed=False)
        Auction.objects.filter(edicts__edict_id__in=upcoming_ids).update(listed=True)
        gone = Auction.objects.filter(pk__in=was_listed, listed=False, house__isnull=False)
        for auction in gone.exclude(news__kind__in=[News.Kind.SOLD, News.Kind.CALLED_OFF]):
            News.objects.create(auction=auction, kind=News.Kind.UNLISTED)


def _concerns(row: edikte.SearchRow, watched: list[Auction]) -> bool:
    """Whether a row at this address could be about a watched auction."""
    return any(
        auction.street and auction.post_code
        and row.address.startswith(auction.post_code) and auction.street in row.address
        for auction in watched
    )  # fmt: skip


def upcoming() -> list[Auction]:
    """The auctions in the tab: still listed and not yet held, soonest first, each with its
    newest verdict (`verdict`, `verdict_reason`) and whether it is `over_budget`."""
    newest = AuctionCheck.objects.filter(auction=OuterRef("pk"), error="").order_by("-at", "-id")
    found = Auction.objects.filter(listed=True, auction_at__gte=timezone.now()).annotate(
        verdict=Subquery(newest.values("verdict")[:1]),
        verdict_reason=Subquery(newest.values("verdict_reason")[:1]),
    )
    max_price = SearchProfile.load().max_price
    found = list(found)
    for auction in found:
        auction.over_budget = bool(
            max_price and auction.minimum_bid and auction.minimum_bid > max_price
        )
    return found


def suitable(auction_list) -> list:
    """Undecided, within budget and judged + or ~. Without an API key nothing is checked,
    so the price rule alone decides."""
    checked = analyses_enabled()
    return [
        a
        for a in auction_list
        if not a.decision
        and not a.over_budget
        and (a.verdict in ("+", "~") if checked else a.verdict != "-")
    ]


def waiting(auction_list) -> int:
    """How many undecided auctions within budget still wait for their check."""
    if not analyses_enabled():
        return 0
    return sum(1 for a in auction_list if not a.decision and not a.over_budget and not a.verdict)


def get_judge() -> AuctionJudge:
    return AuctionJudge(settings.LLM_API_KEY)


def judge_auctions(limit: int = 20) -> None:
    """Give a verdict to upcoming auctions within budget that have none for the current
    criteria. A failed check is tried again a day later. Called by the scheduler."""
    if not analyses_enabled():
        return
    profile = SearchProfile.load()
    retry_before = timezone.now() - dt.timedelta(days=1)
    due = [
        auction
        for auction in upcoming()
        if not auction.decision and not auction.over_budget and _due(auction, profile, retry_before)
    ]
    for auction in due[:limit]:
        _judge(auction, profile)


def _due(auction, profile, retry_before) -> bool:
    latest = auction.checks.first()
    if latest is None:
        return True
    if latest.error:
        return latest.at < retry_before
    return latest.criteria_as_of != profile.changed_at


def _judge(auction: Auction, profile: SearchProfile) -> None:
    check = AuctionCheck(auction=auction, criteria_as_of=profile.changed_at)
    judge = get_judge()
    try:
        reply = judge.judge(judge_input(auction, profile))
    except AnalysisError as error:
        check.error, check.model = str(error), error.model or judge.model
        _bill(check, error.usage)
    else:
        check.model = reply.model
        check.verdict = reply.data.get("verdict", "")
        check.verdict_reason = reply.data.get("verdict_reason", "")
        _bill(check, reply.usage)
    check.save()


def _bill(check: AuctionCheck, usage: dict) -> None:
    check.input_tokens = usage.get("input_tokens", 0)
    check.output_tokens = usage.get("output_tokens", 0)
    check.cost_usd = pricing.cost_usd(check.model, usage) if usage else None


def judge_input(auction: Auction, profile: SearchProfile) -> str:
    criteria = [(label, getattr(profile, name)) for name, label in CRITERIA]
    edict = [
        ("Title", auction.title),
        ("Category", auction.category),
        ("Address", auction.address),
        ("Auction", f"{timezone.localtime(auction.auction_at):%d.%m.%Y}"),
        ("Living area (m²)", auction.living_area),
        ("Plot (m²)", auction.plot_area),
        ("Schätzwert", _eur(auction.estimate)),
        ("Geringstes Gebot", _eur(auction.minimum_bid)),
    ]
    parts = [
        "## Search criteria\n" + _lines(criteria),
        "## The auction\n" + _lines(edict),
    ]
    if auction.description:
        parts.append("## Description from the edict\n" + auction.description)
    return "\n\n".join(parts)


def _lines(pairs) -> str:
    return "\n".join(f"- {label}: {value}" for label, value in pairs if value not in (None, ""))


def _eur(value) -> str:
    return f"€ {value:,}".replace(",", ".") if value is not None else ""


def _read(row: edikte.SearchRow) -> None:
    edict = _fetch_edict(row.edict_id)
    if edict is None:
        return
    with transaction.atomic():
        auction = Auction.objects.filter(register_key=edict.register_key).first()
        if row.upcoming:
            if auction is None or _newer(edict, auction):
                auction = _update(auction or Auction(register_key=edict.register_key), edict)
        elif auction and auction.house_id:
            kind = News.Kind.SOLD if edict.kind.startswith("Zuschlag") else News.Kind.CALLED_OFF
            if not edict.kind.startswith(("Zuschlag", "Entfall")):
                kind = None  # Schriftliche Anbote: nothing the couple need to hear
            if kind:
                News.objects.create(
                    auction=auction, kind=kind, sale_price=edict.sale_price, edict_id=row.edict_id
                )
        EdictRead.objects.create(edict_id=row.edict_id, kind=row.kind, auction=auction)
    if auction and not auction.photo and edict.photo_urls:
        _store_photo(auction, edict.photo_urls[0])


def _read_again(auction: Auction) -> None:
    """A watched auction's edict, for a correction to the same edict."""
    if not auction.listed:
        return
    time.sleep(PAUSE)
    edict = _fetch_edict(auction.edict_id)
    if edict and edict.changed_on and auction.changed_on and edict.changed_on > auction.changed_on:
        with transaction.atomic():
            _update(auction, edict)


def _fetch_edict(edict_id: str) -> edikte.Edict | None:
    try:
        status, body = edikte.http_get(edikte.edict_url(edict_id))
    except OSError as error:
        log.warning("Edict %s: %s", edict_id, error)
        return None
    if status != 200:
        log.warning("Edict %s: HTTP %s", edict_id, status)
        return None
    return edikte.parse_edict(body.decode("utf-8", "replace"), edict_id)


def _update(auction: Auction, edict: edikte.Edict) -> Auction:
    """Apply a newer edict; for a watched auction, tell the couple what changed."""
    if auction.pk and auction.house_id:
        if edict.auction_at and edict.auction_at != auction.auction_at:
            News.objects.create(
                auction=auction,
                kind=News.Kind.MOVED,
                auction_at=edict.auction_at,
                edict_id=edict.edict_id,
            )
        else:
            News.objects.create(auction=auction, kind=News.Kind.CORRECTED, edict_id=edict.edict_id)
    return _apply(auction, edict)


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
    body = _download(url)
    if body is None:
        return
    try:
        image = Image.open(io.BytesIO(body)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        return
    image.thumbnail((PHOTO_EDGE, PHOTO_EDGE))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    auction.photo.save(f"{uuid.uuid4().hex[:12]}.jpg", ContentFile(out.getvalue()))


# The couple's decision

FILE_KINDS = {
    "Langgutachten": Document.Kind.VALUATION_REPORT,
    "Grundriss": Document.Kind.FLOOR_PLAN,
}


def watch(auction: Auction, user) -> House:
    """A house for the auction, with what the edict says; its files follow with the next
    scheduler round. Watching it again gives the same house."""
    with transaction.atomic():
        auction = Auction.objects.select_for_update().get(pk=auction.pk)
        if auction.house:
            return auction.house
        house = House.objects.create(
            title=auction.title[:200],
            address=auction.address,
            address_precision=House.Precision.EXACT if auction.street else "",
            living_area=auction.living_area,
            plot_area=auction.plot_area,
            created_by=user,
            origin=House.Origin.AUCTION,
        )
        if auction.estimate:
            house.prices.create(
                date=timezone.localdate(), price=auction.estimate, source=PricePoint.Source.AUCTION
            )
        if auction.photo:
            with auction.photo.open("rb") as photo:
                house.photo.save("auction.jpg", ContentFile(photo.read()))
        _decide(auction, Auction.Decision.WATCH, user, house=house)
    return house


def dismiss(auction: Auction, user) -> None:
    if not auction.decision:
        _decide(auction, Auction.Decision.DISMISS, user)


def undo(auction: Auction) -> None:
    """Take back "Not for us"; a watched auction keeps its house."""
    if auction.decision == Auction.Decision.DISMISS:
        auction.decision, auction.decided_by, auction.decided_at = "", None, None
        auction.save(update_fields=["decision", "decided_by", "decided_at"])


def _decide(auction, decision, user, house=None):
    auction.decision, auction.decided_by, auction.decided_at = decision, user, timezone.now()
    auction.house = house or auction.house
    auction.save(update_fields=["decision", "decided_by", "decided_at", "house"])


def fetch_watched_files() -> None:
    """Download the files of watched auctions to their houses, then ask for an analysis.
    A file that cannot be read now is tried again in the next round."""
    for auction in Auction.objects.filter(house__isnull=False, files_fetched=False):
        house = auction.house
        have = set(house.documents.values_list("name", flat=True))
        missing = False
        for kind, name, url in auction.files:
            if name in have:
                continue
            data = _download(url)
            if data is None:
                missing = True
                continue
            documents.add(
                data,
                documents.clean_name(name),
                _content_type(name),
                house=house,
                kind=FILE_KINDS.get(kind, Document.Kind.OTHER),
            )
        if not missing:
            auction.files_fetched = True
            auction.save(update_fields=["files_fetched"])
            request_analysis(house, Analysis.Trigger.AUTO, timezone.localdate())


def _download(url) -> bytes | None:
    time.sleep(PAUSE)
    try:
        status, body = edikte.http_get(url)
    except OSError as error:
        log.warning("Auction file %s: %s", url, error)
        return None
    if status != 200:
        log.warning("Auction file %s: HTTP %s", url, status)
        return None
    return body


def _content_type(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".pdf"):
        return "application/pdf"
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".png"):
        return "image/png"
    return "application/octet-stream"
