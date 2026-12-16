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

from nestlog.core import edikte, pricing
from nestlog.core.analysis import CRITERIA, analyses_enabled
from nestlog.core.llm import AnalysisError, AuctionJudge
from nestlog.core.models import Auction, AuctionCheck, EdictRead, SearchProfile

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
    """Within budget and not judged unfit; one not checked yet counts as suitable."""
    return [a for a in auction_list if not a.over_budget and a.verdict != "-"]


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
        if not auction.over_budget and _due(auction, profile, retry_before)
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
